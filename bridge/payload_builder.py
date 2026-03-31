"""PayloadBuilder - assembles the JSON payload sent to the VPS server"""

from __future__ import annotations

import logging

from .utils import infnan_to_zero as rmnan, bytes_to_str, safe_int, speed_ms_to_kmh

logger = logging.getLogger(__name__)


def build_payload(
    team_id: str,
    driver_pseudo: str,
    driver_name: str,
    player_idx: int,
    shmem_data,          # LMUObjectOut
    rest_data,           # RestAPIData
    consumption_stats: dict,
    session_mgr,         # SessionManager
    vehicle_trackers: dict,
) -> dict:
    """Build the complete telemetry payload for the VPS server.

    Maintains the same structure as V3 for backward compatibility
    with the existing Node.js server.

    Args:
        team_id: normalized team identifier
        driver_pseudo: account username
        driver_name: in-game driver name from shared memory
        player_idx: vehicle index in shared memory arrays
        shmem_data: LMUObjectOut from SharedMemoryReader.data
        rest_data: RestAPIData from RestAPIClient.data
        consumption_stats: dict from ConsumptionTracker.get_stats()
        session_mgr: SessionManager instance
        vehicle_trackers: dict of per-vehicle pit stop tracking state
    """
    scor_info = shmem_data.scoring.scoringInfo
    tele = shmem_data.telemetry.telemInfo[player_idx]
    scor_veh = shmem_data.scoring.vehScoringInfo[player_idx]

    time_info = _build_time_info(scor_info, session_mgr.session_name)
    all_vehicles = _build_vehicle_list(shmem_data, vehicle_trackers)
    leader = next((v for v in all_vehicles if v["position"] == 1), None)
    leader_laps = leader["laps"] if leader else 0
    elapsed = rmnan(scor_info.mCurrentET)
    leader_avg = (elapsed / leader_laps) if leader_laps > 0 and elapsed > 0 else 0.0

    # Class position
    my_class = bytes_to_str(scor_veh.mVehicleClass)
    class_vehs = sorted(
        [v for v in all_vehicles if v.get("class") == my_class],
        key=lambda v: v.get("position", 999)
    )
    my_pos = safe_int(scor_veh.mPlace)
    for i, v in enumerate(class_vehs):
        if v["id"] == safe_int(scor_veh.mID):
            my_pos = i + 1
            break

    # Virtual energy from REST API (more precise) or shared memory fallback
    curr_ve = _get_virtual_energy(tele, rest_data)
    max_ve = rest_data.max_virtual_energy if rest_data.max_virtual_energy > 0 else 100.0

    scor_veh_dict = _build_scoring_vehicle(scor_veh)
    scor_veh_dict["classPosition"] = my_pos

    payload = {
        "teamId": team_id,
        "driverName": driver_name,
        "activeDriverId": driver_pseudo,
        **consumption_stats,
        "sessionTimeRemainingSeconds": max(0.0, rmnan(scor_info.mSessionTimeRemaining)),
        "weatherForecast": _build_forecast(rest_data, session_mgr.forecast_key),
        "telemetry": _build_telemetry(tele, scor_veh, rest_data, leader_laps, leader_avg, my_pos, curr_ve, max_ve),
        "scoring": {
            "track": bytes_to_str(scor_info.mTrackName),
            "time": time_info,
            "flags": _build_flags(scor_info),
            "weather": _build_weather_env(scor_info),
            "vehicles": all_vehicles,
            "vehicle_data": scor_veh_dict,
            "length": rmnan(scor_info.mLapDist),
        },
        "rules": _build_rules(scor_info, player_idx),
        "pit": {
            "menu": {},  # pit menu not available in new shared memory (was rF2PitInfo mmap)
            "strategy": _build_pit_strategy(rest_data),
        },
        "weather_det": _build_weather_detail(scor_info),
        "extended": {
            "physics": {},  # physics options not in new shared memory (was rF2Extended)
            "pit_limit": 60.0,  # fallback; not in new shared memory (was rF2Extended.mCurrentPitSpeedLimit)
        },
    }
    return payload


# ──────────────────────────────────────────────
# Private helpers
# ──────────────────────────────────────────────

def _build_telemetry(tele, scor_veh, rest_data, leader_laps, leader_avg, my_pos, curr_ve, max_ve) -> dict:
    w = tele.mWheels
    return {
        "gear": int(tele.mGear),
        "rpm": rmnan(tele.mEngineRPM),
        "speed": speed_ms_to_kmh(tele.mLocalVel.x, tele.mLocalVel.y, tele.mLocalVel.z),
        "maxRpm": rmnan(tele.mEngineMaxRPM),
        "fuel": rmnan(tele.mFuel),
        "fuelCapacity": rmnan(tele.mFuelCapacity),
        "inputs": {
            "thr": rmnan(tele.mFilteredThrottle),
            "brk": rmnan(tele.mFilteredBrake),
            "clt": rmnan(tele.mFilteredClutch),
            "str": rmnan(tele.mFilteredSteering),
        },
        "temps": {
            "oil": rmnan(tele.mEngineOilTemp),
            "water": rmnan(tele.mEngineWaterTemp),
        },
        "tires": {
            "temp": {
                "fl": [rmnan(t) - 273.15 for t in w[0].mTemperature],
                "fr": [rmnan(t) - 273.15 for t in w[1].mTemperature],
                "rl": [rmnan(t) - 273.15 for t in w[2].mTemperature],
                "rr": [rmnan(t) - 273.15 for t in w[3].mTemperature],
            },
            "press": [rmnan(w[i].mPressure) for i in range(4)],
            "wear": [rmnan(w[i].mWear) for i in range(4)],
            "brake_wear": list(rest_data.brake_wear),
            "type": [safe_int(w[i].mSurfaceType) for i in range(4)],
            "brake_temp": [rmnan(w[i].mBrakeTemp) - 273.15 for i in range(4)],
            "compounds": _build_compound_names(tele),
        },
        "electric": _build_electric(tele, scor_veh),
        "virtual_energy": curr_ve,
        "max_virtual_energy": max_ve,
        "leaderLaps": leader_laps,
        "leaderAvgLapTime": round(leader_avg, 3),
        "position": my_pos,
        "lastLap": rmnan(scor_veh.mLastLapTime),
    }


def _build_electric(tele, scor_veh) -> dict:
    # mFuelFraction in scoring is battery charge % for Hypercars (0-255 = 0-100%)
    charge = 0.0
    if hasattr(scor_veh, "mFuelFraction"):
        raw = safe_int(scor_veh.mFuelFraction)
        charge = raw / 255.0 if raw > 0 else rmnan(tele.mBatteryChargeFraction)
    else:
        charge = rmnan(tele.mBatteryChargeFraction)

    return {
        "charge": charge,
        "torque": rmnan(tele.mElectricBoostMotorTorque),
        "rpm": rmnan(tele.mElectricBoostMotorRPM),
        "temp_motor": rmnan(tele.mElectricBoostMotorTemperature),
        "temp_water": rmnan(tele.mElectricBoostWaterTemperature),
        "state": safe_int(tele.mElectricBoostMotorState),
    }


def _build_compound_names(tele) -> dict:
    try:
        front = bytes_to_str(tele.mFrontTireCompoundName)
        rear = bytes_to_str(tele.mRearTireCompoundName)
        return {"fl": front, "fr": front, "rl": rear, "rr": rear}
    except Exception:
        return {"fl": "---", "fr": "---", "rl": "---", "rr": "---"}


def _get_virtual_energy(tele, rest_data) -> float:
    """Return virtual energy as 0-100%. Prefer REST API data."""
    curr = rest_data.current_virtual_energy
    max_ve = rest_data.max_virtual_energy
    if max_ve > 0 and curr >= 0:
        return round((curr / max_ve) * 100.0, 2)
    # Fallback: mStateOfCharge from telemetry (percent)
    return rmnan(tele.mStateOfCharge)


def _build_time_info(scor_info, session_name: str) -> dict:
    return {
        "current": rmnan(scor_info.mCurrentET),
        "end": rmnan(scor_info.mEndET),
        "max_laps": int(scor_info.mMaxLaps),
        "session": session_name,
    }


def _build_flags(scor_info) -> dict:
    yellow_state_raw = scor_info.mYellowFlagState
    # mYellowFlagState is c_char — convert to int safely
    try:
        yellow_state = ord(yellow_state_raw) if isinstance(yellow_state_raw, (bytes, str)) else int(yellow_state_raw)
    except Exception:
        yellow_state = 0

    return {
        "yellow_global": yellow_state,
        "sector_flags": [safe_int(x) for x in scor_info.mSectorFlag],
        "in_realtime": safe_int(scor_info.mInRealtime),
        "start_light": safe_int(scor_info.mStartLight),
        "red_lights_num": safe_int(scor_info.mNumRedLights),
    }


def _build_weather_env(scor_info) -> dict:
    wind = scor_info.mWind
    wind_speed = (rmnan(wind.x) ** 2 + rmnan(wind.y) ** 2 + rmnan(wind.z) ** 2) ** 0.5
    return {
        "ambient_temp": rmnan(scor_info.mAmbientTemp),
        "track_temp": rmnan(scor_info.mTrackTemp),
        "rain": rmnan(scor_info.mRaining),
        "darkness": rmnan(scor_info.mDarkCloud),
        "wetness_path": (rmnan(scor_info.mMinPathWetness), rmnan(scor_info.mMaxPathWetness)),
        "wind_speed": round(wind_speed, 2),
    }


def _build_weather_detail(scor_info) -> dict:
    """Detailed weather info (from scoring, as WeatherData mmap is not available)."""
    return {
        "cloudiness": rmnan(scor_info.mDarkCloud),
        "ambient_temp": rmnan(scor_info.mAmbientTemp),
        "rain_intensity": rmnan(scor_info.mRaining),
        "track_grip": safe_int(scor_info.mTrackGripLevel),
        "cloud_coverage": safe_int(scor_info.mCloudCoverage),
    }


def _build_vehicle_list(shmem_data, vehicle_trackers: dict) -> list[dict]:
    """Build the full vehicle standings list with stint tracking."""
    scor_info = shmem_data.scoring.scoringInfo
    num_vehicles = min(safe_int(scor_info.mNumVehicles), 104)
    all_vehicles = []

    for i in range(num_vehicles):
        v_scor = shmem_data.scoring.vehScoringInfo[i]
        v = _build_scoring_vehicle(v_scor)
        vid = v["id"]
        v_pit = v["in_pits"] == 1
        v_laps = v["laps"]
        pit_c = v["pit_stops"]

        if vid not in vehicle_trackers:
            vehicle_trackers[vid] = {
                "last_pit_lap": v_laps if v_laps > 0 else 0,
                "was_in_pits": v_pit,
                "pit_count": pit_c,
            }

        tr = vehicle_trackers[vid]
        if not tr["was_in_pits"] and v_pit:
            tr["pit_count"] += 1
        if tr["was_in_pits"] and not v_pit:
            tr["last_pit_lap"] = v_laps
        tr["was_in_pits"] = v_pit
        if pit_c > tr["pit_count"]:
            tr["pit_count"] = pit_c
        if tr["last_pit_lap"] > v_laps:
            tr["last_pit_lap"] = 0

        v["stint_laps"] = max(0, v_laps - tr["last_pit_lap"])
        v["pit_stops"] = tr["pit_count"]
        all_vehicles.append(v)

    return all_vehicles


def _build_scoring_vehicle(v_scor) -> dict:
    sector_map = {0: 3, 1: 1, 2: 2}
    return {
        "id": safe_int(v_scor.mID),
        "driver": bytes_to_str(v_scor.mDriverName),
        "vehicle": bytes_to_str(v_scor.mVehicleName),
        "class": bytes_to_str(v_scor.mVehicleClass),
        "position": safe_int(v_scor.mPlace),
        "is_player": safe_int(v_scor.mIsPlayer),
        "laps": int(v_scor.mTotalLaps),
        "sector": sector_map.get(safe_int(v_scor.mSector), 0),
        "status": safe_int(v_scor.mFinishStatus),
        "pit_state": safe_int(v_scor.mPitState),
        "in_pits": safe_int(v_scor.mInPits),
        "pit_group": bytes_to_str(v_scor.mPitGroup),
        "pit_stops": safe_int(v_scor.mNumPitstops),
        "penalties": safe_int(v_scor.mNumPenalties),
        "lap_dist": rmnan(v_scor.mLapDist),
        "best_lap": rmnan(v_scor.mBestLapTime),
        "last_lap": rmnan(v_scor.mLastLapTime),
        "sectors_best": (rmnan(v_scor.mBestSector1), rmnan(v_scor.mBestSector2)),
        "sectors_cur": (rmnan(v_scor.mCurSector1), rmnan(v_scor.mCurSector2)),
        "gap_leader": rmnan(v_scor.mTimeBehindLeader),
        "gap_next": rmnan(v_scor.mTimeBehindNext),
        "flag": safe_int(v_scor.mFlag),
        "under_yellow": bool(v_scor.mUnderYellow),
        "x": rmnan(v_scor.mPos.x),
        "z": rmnan(v_scor.mPos.z),
        "fuel_fraction": safe_int(v_scor.mFuelFraction) / 255.0 if hasattr(v_scor, "mFuelFraction") else 0.0,
        "drs": bool(v_scor.mDRSState) if hasattr(v_scor, "mDRSState") else False,
        "attack_mode": safe_int(v_scor.mAttackMode) if hasattr(v_scor, "mAttackMode") else 0,
    }


def _build_rules(scor_info, player_idx: int) -> dict:
    """Approximate rules data from scoring (Rules mmap not in new shared memory)."""
    game_phase = safe_int(scor_info.mGamePhase)
    yellow_state_raw = scor_info.mYellowFlagState
    try:
        yellow_state = ord(yellow_state_raw) if isinstance(yellow_state_raw, (bytes, str)) else int(yellow_state_raw)
    except Exception:
        yellow_state = 0

    return {
        "sc": {
            "active": 1 if game_phase == 6 else 0,  # 6 = FullCourseYellow/SafetyCar
            "laps": 0,
            "instruction": "",
        },
        "yellow": {
            "detected": 1 if yellow_state > 0 else 0,
            "state": yellow_state,
            "laps": 0,
        },
        "my_status": {},  # participant rules data not available in new shared memory
    }


def _build_forecast(rest_data, forecast_key: str) -> list[dict]:
    """Build weather forecast list for the current session type."""
    node_map = {
        "practice": rest_data.forecast_practice,
        "qualify": rest_data.forecast_qualify,
        "race": rest_data.forecast_race,
    }
    nodes = node_map.get(forecast_key, rest_data.forecast_race)
    result = []
    for node in nodes:
        result.append({
            "rain": float(node.get("rain_chance", 0)) / 100.0,
            "cloud": min(max(float(node.get("sky", 0)), 0) / 10.0, 1.0),
            "temp": float(node.get("temp", 20)),
        })
    return result


def _build_pit_strategy(rest_data) -> dict:
    return {
        "time_min": rest_data.pit_time_min,
        "time_max": rest_data.pit_time_max,
        "fuel_to_add": rest_data.fuel_to_add,
        "penalty_time": rest_data.penalty_time,
    }
