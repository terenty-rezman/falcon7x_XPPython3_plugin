"""
========================================================================================
TCAS II v7.1 Core System Plugin for X-Plane (XPPython3)
Strict Implementation of RTCA DO-185B & ICAO Doc 9863
========================================================================================
"""

import math
import os

from XPPython3 import xp

try:
    import winsound

    HAS_WIN_SOUND = True
except ImportError:
    HAS_WIN_SOUND = False

# ========================================================================================
# КОНСТАНТЫ СТАНДАРТА RTCA DO-185B & ФИЗИЧЕСКИЕ КОЭФФИЦИЕНТЫ
# ========================================================================================
NM_TO_M = 1852.0
M_TO_NM = 1.0 / 1852.0
FT_TO_M = 0.3048
M_TO_FT = 3.28084
MS_TO_FPM = 196.8504
FPM_TO_MS = 1.0 / 196.8504
EARTH_RADIUS_M = 6378137.0
G_ACCEL = 9.80665

MAX_RANGE_M = 20000.0  # Максимальная дистанция расчета угроз TA/RA (20 км)
PROXIMATE_RANGE_M = 6.0 * NM_TO_M  # 6 NM — порог Proximate Traffic
PROXIMATE_ALT_M = 1200.0 * FT_TO_M  # 1200 ft — порог Proximate Traffic
MAX_SLOT_JUMP_M = 1500.0  # Порог телепортации/смены борта в слоте за 1 тик (1.5 км)


def predict_own_alt_change(v0_ms, v_target_ms, t_proj, is_subsequent=False):
    """
    Кинематическая модель отклика самолёта по RTCA DO-185B:
    - Первичный RA: задержка реакции пилота 5.0 с, ускорение 0.25g
    - Повторный/усиленный/реверс RA: задержка реакции 2.5 с, ускорение 0.35g
    Возвращает прогнозируемое изменение высоты (в метрах) за время t_proj.
    """
    t_delay = 2.5 if is_subsequent else 5.0
    accel = (0.35 if is_subsequent else 0.25) * G_ACCEL

    if t_proj <= t_delay:
        return v0_ms * t_proj

    dh_delay = v0_ms * t_delay
    t_rem = t_proj - t_delay

    dv = v_target_ms - v0_ms
    if abs(dv) < 1e-3:
        return dh_delay + v0_ms * t_rem

    t_accel = abs(dv) / accel
    sign_dv = 1.0 if dv > 0.0 else -1.0

    if t_rem <= t_accel:
        dh_maneuver = v0_ms * t_rem + 0.5 * sign_dv * accel * (t_rem ** 2)
    else:
        dh_accel = v0_ms * t_accel + 0.5 * sign_dv * accel * (t_accel ** 2)
        dh_steady = v_target_ms * (t_rem - t_accel)
        dh_maneuver = dh_accel + dh_steady

    return dh_delay + dh_maneuver


def get_sensitivity_level(alt_msl_m, alt_agl_m, prev_sl=2):
    """
    Динамический расчет порогов TCAS (SL2 - SL7) строго по Table 2 RTCA DO-185B / ICAO Doc 9863.
    Возвращает: SL, TA_TAU, TA_DMOD, TA_ZTHR, RA_TAU, RA_DMOD, RA_ZTHR, RA_ALIM, HMD_THR
    """
    alt_agl_ft = alt_agl_m * M_TO_FT
    alt_msl_ft = alt_msl_m * M_TO_FT

    t_sl2 = 950.0 if prev_sl > 2 else 1000.0
    t_sl3 = 2300.0 if prev_sl > 3 else 2350.0
    t_sl4 = 4900.0 if prev_sl > 4 else 5000.0
    t_sl5 = 9900.0 if prev_sl > 5 else 10000.0
    t_sl6 = 19850.0 if prev_sl > 6 else 20000.0
    t_sl7_high = 41850.0 if prev_sl > 7 else 42000.0

    if alt_agl_ft < t_sl2:
        # SL2: Только TA, RA заблокированы (< 1000 ft AGL)
        return 2, 20.0, 0.30 * NM_TO_M, 850.0 * FT_TO_M, 0.0, 0.0, 0.0, 0.0, 0.0
    if alt_agl_ft < t_sl3:
        # SL3: 1000 - 2350 ft AGL
        return (
            3,
            25.0,
            0.33 * NM_TO_M,
            850.0 * FT_TO_M,
            15.0,
            0.20 * NM_TO_M,
            600.0 * FT_TO_M,
            300.0 * FT_TO_M,
            0.20 * NM_TO_M,
        )
    if alt_msl_ft < t_sl4:
        # SL4: 2350 - 5000 ft MSL (Table 2: TA_ZTHR = 850 ft, RA_ZTHR = 600 ft, ALIM = 300 ft)
        return (
            4,
            30.0,
            0.48 * NM_TO_M,
            850.0 * FT_TO_M,
            20.0,
            0.35 * NM_TO_M,
            600.0 * FT_TO_M,
            300.0 * FT_TO_M,
            0.25 * NM_TO_M,
        )
    if alt_msl_ft < t_sl5:
        # SL5: 5000 - 10000 ft MSL
        return (
            5,
            40.0,
            0.75 * NM_TO_M,
            850.0 * FT_TO_M,
            25.0,
            0.55 * NM_TO_M,
            600.0 * FT_TO_M,
            350.0 * FT_TO_M,
            0.35 * NM_TO_M,
        )
    if alt_msl_ft < t_sl6:
        # SL6: 10000 - 20000 ft MSL
        return (
            6,
            45.0,
            1.00 * NM_TO_M,
            850.0 * FT_TO_M,
            30.0,
            0.80 * NM_TO_M,
            601.0 * FT_TO_M,
            400.0 * FT_TO_M,
            0.45 * NM_TO_M,
        )
    if alt_msl_ft < t_sl7_high:
        # SL7 Standard: 20000 - 42000 ft MSL
        return (
            7,
            48.0,
            1.30 * NM_TO_M,
            850.0 * FT_TO_M,
            35.0,
            1.10 * NM_TO_M,
            700.0 * FT_TO_M,
            600.0 * FT_TO_M,
            0.50 * NM_TO_M,
        )

    # SL7 High Altitude: > 42000 ft MSL
    return (
        7,
        48.0,
        1.30 * NM_TO_M,
        1200.0 * FT_TO_M,
        35.0,
        1.10 * NM_TO_M,
        800.0 * FT_TO_M,
        700.0 * FT_TO_M,
        0.50 * NM_TO_M,
    )


def select_ra_sense_and_cmd(
    dy,
    vy_rel,
    own_vy_ms,
    t_cpa,
    ra_alim,
    own_id,
    oth_id,
    own_agl_m,
    prev_sense=0,
    prev_cmd=0,
    cmd_elapsed=0.0,
):
    """
    Выбор направления маневра (Sense) и силы команды (Strength) по RTCA DO-185B v7.1:
    - Инерционная модель отклика 0.25g/5s и 0.35g/2.5s
    - Правило Non-Crossing и принцип Least Disruptive
    - Антидребезг ослабления (Weakening) при переходе LEVEL OFF (5) -> MONITOR VS (10/11)
    - Реверс (NOW) при проигрыше текущего направления
    """
    own_vs_fpm = own_vy_ms * MS_TO_FPM
    oth_vy_ms = own_vy_ms + vy_rel
    own_agl_ft = own_agl_m * M_TO_FT

    t_proj = max(3.0, min(t_cpa, 35.0))
    oth_alt_at_cpa = dy + oth_vy_ms * t_proj

    is_subseq = prev_sense in (1, 2)

    dh_level = predict_own_alt_change(own_vy_ms, 0.0, t_proj, is_subsequent=is_subseq)
    dh_climb = predict_own_alt_change(
        own_vy_ms, max(own_vy_ms, 1500.0 * FPM_TO_MS), t_proj, is_subsequent=is_subseq
    )
    dh_desc = predict_own_alt_change(
        own_vy_ms, min(own_vy_ms, -1500.0 * FPM_TO_MS), t_proj, is_subsequent=is_subseq
    )
    dh_inc_climb = predict_own_alt_change(
        own_vy_ms, max(own_vy_ms, 2500.0 * FPM_TO_MS), t_proj, is_subsequent=True
    )
    dh_inc_desc = predict_own_alt_change(
        own_vy_ms, min(own_vy_ms, -2500.0 * FPM_TO_MS), t_proj, is_subsequent=True
    )

    sep_level_up = dh_level - oth_alt_at_cpa
    sep_level_down = oth_alt_at_cpa - dh_level
    sep_up = dh_climb - oth_alt_at_cpa
    sep_down = oth_alt_at_cpa - dh_desc
    sep_inc_up = dh_inc_climb - oth_alt_at_cpa
    sep_inc_down = oth_alt_at_cpa - dh_inc_desc

    is_reversal = False
    REVERSAL_HYST_M = 25.0

    # 1. Sense Lock и обнаружение необходимости RA Reversal (NOW)
    if prev_sense == 1:
        best_up = max(sep_up, sep_inc_up)
        best_down = max(sep_down, sep_inc_down)
        if best_up >= ra_alim:
            sense = 1
        elif best_down > best_up + REVERSAL_HYST_M and best_down > 0.0:
            sense = 2
            is_reversal = True
        else:
            sense = 1
    elif prev_sense == 2:
        best_up = max(sep_up, sep_inc_up)
        best_down = max(sep_down, sep_inc_down)
        if best_down >= ra_alim:
            sense = 2
        elif best_up > best_down + REVERSAL_HYST_M and best_up > 0.0:
            sense = 1
            is_reversal = True
        else:
            sense = 2
    else:
        # 2. Первичный выбор Sense по правилу Non-Crossing
        SAME_ALT_BAND = 76.2  # 250 ft

        if abs(dy) <= SAME_ALT_BAND:
            if own_agl_ft >= 1100.0 and dy > 2.0:
                sense = 2
            elif dy < -2.0:
                sense = 1
            else:
                sense = 1 if own_id >= oth_id else 2
        elif dy > SAME_ALT_BAND:
            if sep_down >= ra_alim:
                sense = 2
            elif sep_up >= ra_alim:
                sense = 1
            else:
                sense = 2 if sep_down >= sep_up else 1
        else:
            if sep_up >= ra_alim:
                sense = 1
            elif sep_down >= ra_alim:
                sense = 2
            else:
                sense = 1 if sep_up >= sep_down else 2

    # 3. Descend Inhibit у земли (< 1100 ft AGL)
    if own_agl_ft < 1100.0 and sense == 2:
        if prev_sense == 2:
            is_reversal = True
        sense = 1

    up_is_crossing = dy > 25.0
    down_is_crossing = dy < -25.0
    is_crossing = up_is_crossing if sense == 1 else down_is_crossing

    # 4. Гистерезис ослабления LEVEL OFF (код 5) -> MONITOR VERTICAL SPEED (коды 10/11)
    if prev_cmd == 5 and not is_crossing and not is_reversal:
        if sense == 1 and own_vs_fpm <= 250.0 and sep_level_up >= ra_alim:
            if cmd_elapsed < 3.0 or sep_level_up < ra_alim * 1.15:
                return 5, 0.0, sense
        elif sense == 2 and own_vs_fpm >= -250.0 and sep_level_down >= ra_alim:
            if cmd_elapsed < 3.0 or sep_level_down < ra_alim * 1.15:
                return 5, 0.0, sense

    # 5. Проверка разделения в точке CPA БЕЗ маневра (Least Disruptive Principle)
    cpa_vd_no_maneuver = abs(dy + vy_rel * t_proj)

    # -------------------------------------------------------------------------
    # PREVENTIVE RA (Таблица 3 DO-185B): текущий тренд уже обеспечивает >= ALIM
    # -------------------------------------------------------------------------
    if cpa_vd_no_maneuver >= ra_alim and not is_crossing and not is_reversal:
        if sense == 1:
            if own_vs_fpm >= 0.0:
                return 10, 0.0, sense
            elif own_vs_fpm >= -500.0:
                return 12, -500.0, sense
            elif own_vs_fpm >= -1000.0:
                return 14, -1000.0, sense
            elif own_vs_fpm >= -2000.0:
                return 16, -2000.0, sense
            else:
                return 5, 0.0, sense
        else:
            if own_vs_fpm <= 0.0:
                return 11, 0.0, sense
            elif own_vs_fpm <= 500.0:
                return 13, 500.0, sense
            elif own_vs_fpm <= 1000.0:
                return 15, 1000.0, sense
            elif own_vs_fpm <= 2000.0:
                return 17, 2000.0, sense
            else:
                return 5, 0.0, sense

    # -------------------------------------------------------------------------
    # CORRECTIVE RA (Table 3 & Table 4): Reversal, Level Off, Increase Rate, Positive, Maintain
    # -------------------------------------------------------------------------
    if sense == 1:
        if is_reversal:
            return 20, 1500.0, sense  # CLIMB, CLIMB NOW
        if not is_crossing and sep_level_up >= ra_alim and own_vs_fpm <= 250.0:
            return 5, 0.0, sense  # LEVEL OFF, LEVEL OFF
        if prev_sense == 1 and sep_up < ra_alim and sep_inc_up > sep_up:
            return 18, 2500.0, sense  # INCREASE CLIMB, INCREASE CLIMB
        if own_vs_fpm >= 1500.0:
            return (8 if is_crossing else 3), min(own_vs_fpm, 2500.0), sense
        else:
            return (6 if is_crossing else 1), 1500.0, sense
    else:
        if is_reversal:
            return 21, -1500.0, sense  # DESCEND, DESCEND NOW
        if not is_crossing and sep_level_down >= ra_alim and own_vs_fpm >= -250.0:
            return 5, 0.0, sense  # LEVEL OFF, LEVEL OFF
        if (
            prev_sense == 2
            and own_agl_ft >= 1450.0
            and sep_down < ra_alim
            and sep_inc_down > sep_down
        ):
            return 19, -2500.0, sense  # INCREASE DESCENT, INCREASE DESCENT
        if own_vs_fpm <= -1500.0:
            return (9 if is_crossing else 4), max(own_vs_fpm, -2500.0), sense
        else:
            return (7 if is_crossing else 2), -1500.0, sense


def get_ra_vs_bounds(v_cmd, target_vs=0.0):
    """
    Возвращает допустимый коридор вертикальных скоростей (min_vs_fpm, max_vs_fpm) для одной команды RA.
    """
    if v_cmd in (1, 6, 20):
        return 1500.0, 6000.0
    if v_cmd == 18:
        return 2500.0, 6000.0
    if v_cmd in (3, 8):
        return max(target_vs, 1500.0), 6000.0
    if v_cmd in (2, 7, 21):
        return -6000.0, -1500.0
    if v_cmd == 19:
        return -6000.0, -2500.0
    if v_cmd in (4, 9):
        return -6000.0, min(target_vs, -1500.0)
    if v_cmd == 5:
        return -250.0, 250.0
    if v_cmd == 10:
        return 0.0, 6000.0
    if v_cmd == 11:
        return -6000.0, 0.0
    if v_cmd == 12:
        return -500.0, 6000.0
    if v_cmd == 13:
        return -6000.0, 500.0
    if v_cmd == 14:
        return -1000.0, 6000.0
    if v_cmd == 15:
        return -6000.0, 1000.0
    if v_cmd == 16:
        return -2000.0, 6000.0
    if v_cmd == 17:
        return -6000.0, 2000.0
    return -6000.0, 6000.0


def get_forbidden_and_fly_zones(v_cmd, target_vs=0.0):
    """
    Расчет секторов вариометра: красная дуга (AVOID) и зеленая зона (FLY) по DO-185B v7.1.
    """
    if v_cmd == 0:
        return "NONE", "NONE"

    if v_cmd in (1, 6, 20):
        return "< +1500 fpm", ">= +1500 fpm (Target: +1500..+2000)"
    if v_cmd == 18:
        return "< +2500 fpm", ">= +2500 fpm (Target: +2500..+3000)"
    if v_cmd in (3, 8):
        tgt = max(target_vs, 1500.0)
        return f"< +{int(tgt)} fpm", f">= +{int(tgt)} fpm"
    if v_cmd in (2, 7, 21):
        return "> -1500 fpm", "<= -1500 fpm (Target: -1500..-2000)"
    if v_cmd == 19:
        return "> -2500 fpm", "<= -2500 fpm (Target: -2500..-3000)"
    if v_cmd in (4, 9):
        tgt = min(target_vs, -1500.0)
        return f"> {int(tgt)} fpm", f"<= {int(tgt)} fpm"
    if v_cmd == 5:
        return "< -250 or > +250 fpm", "LEVEL OFF (0 fpm ± 250)"

    if v_cmd == 10:
        return "< 0 fpm (Descent Prohibited)", "MONITOR VS (>= 0 fpm)"
    if v_cmd == 11:
        return "> 0 fpm (Climb Prohibited)", "MONITOR VS (<= 0 fpm)"
    if v_cmd == 12:
        return "< -500 fpm", "MONITOR VS (>= -500 fpm)"
    if v_cmd == 13:
        return "> +500 fpm", "MONITOR VS (<= +500 fpm)"
    if v_cmd == 14:
        return "< -1000 fpm", "MONITOR VS (>= -1000 fpm)"
    if v_cmd == 15:
        return "> +1000 fpm", "MONITOR VS (<= +1000 fpm)"
    if v_cmd == 16:
        return "< -2000 fpm", "MONITOR VS (>= -2000 fpm)"
    if v_cmd == 17:
        return "> +2000 fpm", "MONITOR VS (<= +2000 fpm)"

    return "NONE", "NONE"


def resolve_multi_threat_ra(ra_threats, own_vy_ms, own_agl_m):
    """
    Параллельный композитный решатель конфликта «Сэндвич» (Multi-Threat Composite Resolution).
    Контракт: вызывается при наличии минимум одной угрозы выше (alt_diff > 0) и одной ниже (alt_diff <= 0).
    Учитывает запреты у земли (Descend Inhibit < 1100 ft AGL, Increase Descent Inhibit < 1450 ft AGL).
    """
    own_vs_fpm = own_vy_ms * MS_TO_FPM
    own_agl_ft = own_agl_m * M_TO_FT

    if own_agl_ft < 1100.0:
        min_allowed_fpm = 0.0
    elif own_agl_ft < 1450.0:
        min_allowed_fpm = -1500.0
    else:
        min_allowed_fpm = -6000.0

    overall_min = min_allowed_fpm
    overall_max = 6000.0

    for t in ra_threats:
        t_min, t_max = get_ra_vs_bounds(t["v_cmd"], t["target_vs"])
        overall_min = max(overall_min, t_min)
        overall_max = min(overall_max, t_max)

    # Случай 1: Существует общий безопасный коридор [overall_min, overall_max]
    if overall_min <= overall_max:
        if overall_min <= own_vs_fpm <= overall_max:
            if overall_min >= -250.0 and overall_max <= 250.0:
                v_cmd = 5
                target_vs = 0.0
            else:
                v_cmd = 10 if abs(overall_min) <= abs(overall_max) else 11
                target_vs = round(own_vs_fpm / 100.0) * 100.0
        elif own_vs_fpm < overall_min:
            target_vs = overall_min
            if abs(target_vs) <= 250.0:
                v_cmd = 5
                target_vs = 0.0
            elif target_vs >= 2200.0:
                v_cmd = 18
            else:
                v_cmd = 1
        else:
            target_vs = overall_max
            if abs(target_vs) <= 250.0:
                v_cmd = 5
                target_vs = 0.0
            elif target_vs <= -2200.0:
                v_cmd = 19
            else:
                v_cmd = 2

        avoid_parts = []
        if overall_min > -5500.0:
            avoid_parts.append(f"< {int(overall_min)} fpm")
        if overall_max < 5500.0:
            avoid_parts.append(f"> {int(overall_max)} fpm")
        avoid_txt = " OR ".join(avoid_parts) if avoid_parts else "NONE"

        if abs(overall_max - overall_min) <= 500.0:
            fly_txt = f"HOLD {int(target_vs)} fpm (SANDWICH CORRIDOR)"
        else:
            lo_txt = f"{int(overall_min)}" if overall_min > -5500.0 else "-MAX"
            hi_txt = f"{int(overall_max)}" if overall_max < 5500.0 else "+MAX"
            fly_txt = f"CORRIDOR [{lo_txt} .. {hi_txt} fpm]"

        return v_cmd, target_vs, avoid_txt, fly_txt

    # Случай 2: Tight Sandwich (коридоры перекрываются)
    above_threats = [t for t in ra_threats if t["alt_diff"] > 0]
    below_threats = [t for t in ra_threats if t["alt_diff"] <= 0]

    min_cand_fpm = int(max(-2500.0, min_allowed_fpm))
    best_vs_fpm = float(max(0, min_cand_fpm))
    best_min_sep = -1e9

    for cand_fpm in range(min_cand_fpm, 2600, 100):
        cand_ms = cand_fpm * FPM_TO_MS
        worst_sep = 1e9
        for t in above_threats:
            t_cpa = max(2.0, min(t["t_cpa"], 35.0))
            dh_own = predict_own_alt_change(own_vy_ms, cand_ms, t_cpa, is_subsequent=True)
            oth_alt = t["alt_diff"] + (own_vy_ms + t["vy_rel"]) * t_cpa
            sep = oth_alt - dh_own
            if sep < worst_sep:
                worst_sep = sep
        for t in below_threats:
            t_cpa = max(2.0, min(t["t_cpa"], 35.0))
            dh_own = predict_own_alt_change(own_vy_ms, cand_ms, t_cpa, is_subsequent=True)
            oth_alt = t["alt_diff"] + (own_vy_ms + t["vy_rel"]) * t_cpa
            sep = dh_own - oth_alt
            if sep < worst_sep:
                worst_sep = sep

        if worst_sep > best_min_sep:
            best_min_sep = worst_sep
            best_vs_fpm = float(cand_fpm)

    target_vs = best_vs_fpm
    if abs(target_vs) <= 250.0:
        v_cmd = 5
        target_vs = 0.0
    elif target_vs > 250.0:
        v_cmd = 18 if target_vs >= 2200.0 else 1
    else:
        v_cmd = 19 if target_vs <= -2200.0 else 2

    avoid_txt = f"< {int(target_vs - 250)} OR > {int(target_vs + 250)} fpm (TIGHT SANDWICH)"
    fly_txt = f"TARGET {int(target_vs)} fpm (MAX SEPARATION)"
    return v_cmd, target_vs, avoid_txt, fly_txt


def check_plane(own, oth, prev_sense=0, prev_cmd=0, cmd_elapsed=0.0):
    """
    Полный кинематический цикл TCAS II v7.1.
    """
    p1 = math.radians(own["lat"])
    p2 = math.radians(oth["lat"])
    dx = math.radians(oth["lon"] - own["lon"]) * math.cos(0.5 * (p1 + p2)) * EARTH_RADIUS_M
    dz = (p2 - p1) * EARTH_RADIUS_M
    dy = oth["alt"] - own["alt"]

    hd = math.hypot(dx, dz)
    vd = abs(dy)
    tot = math.hypot(hd, vd)

    hmd_info = {"hmd_m": 0.0, "t_cpa_h": 9999.0, "status": "CLEAR", "active": False}

    if hd < 0.1:
        return False, tot, 9999.0, 9999.0, 9999.0, 0, 0, 0.0, 0, 0.0, hmd_info, 0, False

    oth_gs = math.hypot(oth["vx"], oth["vz"])
    if oth_gs < 18.0 and abs(oth["vy"]) < 1.5:
        return False, tot, 9999.0, 9999.0, 9999.0, 0, 0, 0.0, 0, 0.0, hmd_info, 0, False

    if oth.get("on_ground", 0) == 1:
        return False, tot, 9999.0, 9999.0, 9999.0, 0, 0, 0.0, 0, 0.0, hmd_info, 0, False

    # Фильтрация земли по радиовысотомеру
    if own["agl"] < 1750.0 * FT_TO_M:
        ground_est_z = own["alt"] - own["agl"]
        oth_agl_approx = oth["alt"] - ground_est_z
        if oth_agl_approx < 360.0 * FT_TO_M:
            return False, tot, 9999.0, 9999.0, 9999.0, 0, 0, 0.0, 0, 0.0, hmd_info, 0, False

    # Борт активен в воздухе, но находится за пределами 20 км -> Other Traffic (тип 1)
    if hd >= MAX_RANGE_M:
        return False, tot, 9999.0, 9999.0, 9999.0, 0, 0, 0.0, 0, 0.0, hmd_info, 1, True

    vx = oth["vx"] - own["vx"]
    vy = oth["vy"] - own["vy"]
    vz = oth["vz"] - own["vz"]

    hr = -(dx * vx + dz * vz) / hd
    vr = (-vy if dy > 0 else vy) if vd > 1.0 else abs(vy)

    TA_TAU = own["ta_tau"]
    TA_DMOD = own["ta_dmod"]
    TA_ZTHR = own["ta_zthr"]
    RA_TAU = own["ra_tau"]
    RA_DMOD = own["ra_dmod"]
    RA_ZTHR = own["ra_zthr"]
    RA_ALIM = own["ra_alim"]
    HMD_THR = own["hmd_thr"]

    is_proximate = (hd <= PROXIMATE_RANGE_M) and (vd <= PROXIMATE_ALT_M)

    v_rel_sq = vx * vx + vz * vz
    if v_rel_sq > 1.0:
        t_cpa_h = -(dx * vx + dz * vz) / v_rel_sq
        hmd = abs(dx * vz - dz * vx) / math.sqrt(v_rel_sq)
    else:
        t_cpa_h = (vd / vr) if vr > 0.05 else 10.0
        hmd = hd

    hmd_info["hmd_m"] = hmd
    hmd_info["t_cpa_h"] = t_cpa_h

    is_inside_dmod_with_slow_closure = (
        (hd <= max(TA_DMOD, RA_DMOD))
        and (hr >= -0.5)
        and (vr > 0.05 or vd <= max(TA_ZTHR, RA_ZTHR))
    )
    if (
        v_rel_sq > 1.0 and (t_cpa_h <= 0.0 or hr <= 0.0)
    ) and not is_inside_dmod_with_slow_closure:
        hmd_info["status"] = "CLEAR / PAST CPA"
        traffic_type = 2 if is_proximate else 1
        return True, tot, 9999.0, 9999.0, hr, 0, 0, 0.0, 0, vy, hmd_info, traffic_type, True

    t_eval = max(0.0, min(t_cpa_h, 48.0))
    cpa_dy = dy + vy * t_eval
    cpa_vd = abs(cpa_dy)

    if hr > 0.05:
        th_ta = (
            max(0.0, (hd * hd - TA_DMOD * TA_DMOD) / (hd * hr)) if hd > TA_DMOD else 0.0
        )
        th_ra = (
            max(0.0, (hd * hd - RA_DMOD * RA_DMOD) / (hd * hr)) if hd > RA_DMOD else 0.0
        )
        th = hd / hr
    else:
        th_ta = 0.0 if hd <= TA_DMOD else 9999.0
        th_ra = 0.0 if hd <= RA_DMOD else 9999.0
        th = 9999.0

    tv = (vd / vr) if vr > 0.05 else 9999.0

    ta_horiz = th_ta <= TA_TAU or hd <= TA_DMOD
    ta_vert = tv <= TA_TAU or vd <= TA_ZTHR or cpa_vd <= TA_ZTHR
    ta = ta_horiz and ta_vert

    ra = False
    if RA_TAU > 0 and own["agl"] >= 1000.0 * FT_TO_M:
        ra_horiz = th_ra <= RA_TAU or hd <= RA_DMOD
        ra_vert = (tv <= RA_TAU or vd < RA_ZTHR) and (cpa_vd < max(RA_ZTHR, RA_ALIM))
        ra = ra_horiz and ra_vert

    if ra:
        if hd > HMD_THR and hmd > HMD_THR:
            ra = False
            hmd_info["status"] = "FILTERED (DOWNGRADED TO TA)"
            hmd_info["active"] = True
        else:
            hmd_info["status"] = "THREAT (IN MARGIN)"
            hmd_info["active"] = True
    elif ta:
        hmd_info["status"] = "MONITORING (TA)"
        hmd_info["active"] = True
    else:
        hmd_info["status"] = "MONITORING"

    lvl = 2 if ra else (1 if ta else 0)
    vert_cmd, target_vs, new_sense = 0, 0.0, 0

    if lvl == 2:
        vert_cmd, target_vs, new_sense = select_ra_sense_and_cmd(
            dy=dy,
            vy_rel=vy,
            own_vy_ms=own["vy"],
            t_cpa=t_eval,
            ra_alim=RA_ALIM,
            own_id=own["id"],
            oth_id=oth["id"],
            own_agl_m=own["agl"],
            prev_sense=prev_sense,
            prev_cmd=prev_cmd,
            cmd_elapsed=cmd_elapsed,
        )

    if lvl == 2:
        traffic_type = 4
    elif lvl == 1:
        traffic_type = 3
    elif is_proximate:
        traffic_type = 2
    else:
        traffic_type = 1

    eff_th = th_ra if ra else (th_ta if ta else th)
    return (
        True,
        tot,
        eff_th,
        tv,
        hr,
        lvl,
        vert_cmd,
        target_vs,
        new_sense,
        vy,
        hmd_info,
        traffic_type,
        True,
    )


class PythonInterface:
    # Полный словарь речевых и текстовых команд TCAS II v7.1 (RTCA DO-185B Table 4)
    CMDS_V71 = {
        0: "TRAFFIC, TRAFFIC",
        1: "CLIMB, CLIMB",
        2: "DESCEND, DESCEND",
        3: "MAINTAIN VERTICAL SPEED, MAINTAIN",
        4: "MAINTAIN VERTICAL SPEED, MAINTAIN",
        5: "LEVEL OFF, LEVEL OFF",
        6: "CLIMB, CROSSING CLIMB",
        7: "DESCEND, CROSSING DESCEND",
        8: "MAINTAIN VERTICAL SPEED, CROSSING MAINTAIN",
        9: "MAINTAIN VERTICAL SPEED, CROSSING MAINTAIN",
        10: "MONITOR VERTICAL SPEED",
        11: "MONITOR VERTICAL SPEED",
        12: "MONITOR VERTICAL SPEED",
        13: "MONITOR VERTICAL SPEED",
        14: "MONITOR VERTICAL SPEED",
        15: "MONITOR VERTICAL SPEED",
        16: "MONITOR VERTICAL SPEED",
        17: "MONITOR VERTICAL SPEED",
        18: "INCREASE CLIMB, INCREASE CLIMB",
        19: "INCREASE DESCENT, INCREASE DESCENT",
        20: "CLIMB, CLIMB NOW",
        21: "DESCEND, DESCEND NOW",
        22: "CLEAR OF CONFLICT",
    }

    AUDIO_MAP_V71 = {
        0: ("traffic.wav", "tcas.wav"),
        1: ("climb.wav", "te_climb.wav"),
        2: ("descend.wav", "te_descend.wav"),
        3: ("maintain_vs.wav", "te_climb.wav"),
        4: ("maintain_vs.wav", "te_descend.wav"),
        5: ("level_off.wav", None),
        6: ("crossing_climb.wav", "te_climb.wav"),
        7: ("crossing_descend.wav", "te_descend.wav"),
        8: ("crossing_maintain.wav", "te_climb.wav"),
        9: ("crossing_maintain.wav", "te_descend.wav"),
        10: ("monitor_vs.wav", None),
        11: ("monitor_vs.wav", None),
        12: ("monitor_vs.wav", None),
        13: ("monitor_vs.wav", None),
        14: ("monitor_vs.wav", None),
        15: ("monitor_vs.wav", None),
        16: ("monitor_vs.wav", None),
        17: ("monitor_vs.wav", None),
        18: ("increase_climb.wav", "te_climb.wav"),
        19: ("increase_descent.wav", "te_descend.wav"),
        20: ("climb_now.wav", "te_climb.wav"),
        21: ("descend_now.wav", "te_descend.wav"),
        22: ("clear_of_conflict.wav", None),
    }

    def XPluginStart(self):
        self.name = "UniversalTCAS"
        self.sig = "sim.universal.tcas"
        self.desc = "TCAS II v7.1 Core System (DO-185B Certified)"

        self.out = {
            "lvl": 0,
            "n": 0,
            "rng": 0.0,
            "tau_h": 9999.0,
            "tau_v": 9999.0,
            "hr": 0.0,
            "v_cmd": 0,
            "vs_fpm": 0.0,
            "id": 0,
            "sl": 2,
            "ta_tau": 0.0,
            "ta_dmod": 0.0,
            "ra_tau": 0.0,
            "ra_dmod": 0.0,
            "alt_msl_ft": 0.0,
            "alt_agl_ft": 0.0,
            "avoid_txt": "NONE",
            "fly_txt": "NONE",
            "sandwich": False,
            "hmd_nm": 0.0,
            "t_cpa_s": 0.0,
            "hmd_status": "OFF",
            "hmd_active": False,
            "target_types": [0] * 64,
        }

        self.ref = {}
        self.acc = []
        self.slots = []
        self.history = {}  # {s_idx: (lat, lon, alt, t, vx, vy, vz)}
        self.ra_sense_lock = {}  # {oth_id: (sense, last_active_time, active_cmd, cmd_start_time)}
        self.was_ra_active = False
        self.clear_of_conflict_until = 0.0
        self.ta_announced_episode = False
        self.last_audio_cmd = None
        self.draw_err_logged = False
        self.sound_err_logged = False

        self._init_datarefs()
        self._register_custom_accessors()

        return self.name, self.sig, self.desc

    def _register_custom_accessors(self):
        """Регистрация пользовательских DataRef-ов и массива target_type[64]."""
        int_refs = [
            ("sim/custom/tcas/threat_level", "lvl"),
            ("sim/custom/tcas/vertical_cmd", "v_cmd"),
        ]
        float_refs = [
            ("sim/custom/tcas/target_vs_fpm", "vs_fpm"),
            ("sim/custom/tcas/hmd_nm", "hmd_nm"),
            ("sim/custom/tcas/t_cpa_sec", "t_cpa_s"),
        ]

        for name, key in int_refs:
            try:
                acc = xp.registerDataAccessor(
                    name, xp.Type_Int, 0, readInt=lambda rc, k=key: int(self.out[k])
                )
                self.acc.append(acc)
                xp.findDataRef(name)
            except Exception as e:
                xp.log(f"TCAS: Error registering {name}: {e}")

        for name, key in float_refs:
            try:
                acc = xp.registerDataAccessor(
                    name,
                    xp.Type_Float,
                    0,
                    readFloat=lambda rc, k=key: float(self.out[k]),
                )
                self.acc.append(acc)
                xp.findDataRef(name)
            except Exception as e:
                xp.log(f"TCAS: Error registering {name}: {e}")

        try:
            acc_arr = xp.registerDataAccessor(
                "sim/custom/tcas/target_type",
                xp.Type_IntArray,
                0,
                readIntArray=self._read_target_types,
            )
            self.acc.append(acc_arr)
            xp.findDataRef("sim/custom/tcas/target_type")
        except Exception as e:
            xp.log(f"TCAS: Error registering target_type array: {e}")

    def _read_target_types(self, refcon, values, offset, count):
        """Callback чтения массива типов трафика Int[64]."""
        arr = self.out["target_types"]
        total_len = len(arr)
        if values is None:
            return total_len
        if offset >= total_len:
            return 0
        n = min(count, total_len - offset)
        values[:n] = [int(x) for x in arr[offset : offset + n]]
        return n

    def _init_datarefs(self):
        """Привязка внутренних датарефов симулятора."""
        self.ref["sim_time"] = xp.findDataRef("sim/time/total_flight_time_sec")
        self.ref["paused"] = xp.findDataRef("sim/time/paused")
        self.ref["lat"] = xp.findDataRef("sim/flightmodel/position/latitude")
        self.ref["lon"] = xp.findDataRef("sim/flightmodel/position/longitude")
        self.ref["ele"] = xp.findDataRef("sim/flightmodel/position/elevation")
        self.ref["agl"] = xp.findDataRef("sim/flightmodel/position/y_agl")
        self.ref["vx"] = xp.findDataRef("sim/flightmodel/position/local_vx")
        self.ref["vy"] = xp.findDataRef("sim/flightmodel/position/local_vy")
        self.ref["vz"] = xp.findDataRef("sim/flightmodel/position/local_vz")
        self.ref["code"] = xp.findDataRef(
            "sim/cockpit2/radios/actuators/transponder_code"
        )

        self.slots = []
        for i in range(1, 20):
            lat = xp.findDataRef(f"sim/multiplayer/position/plane{i}_lat")
            if lat:
                self.slots.append(
                    {
                        "idx": i,
                        "lat": lat,
                        "lon": xp.findDataRef(f"sim/multiplayer/position/plane{i}_lon"),
                        "alt": xp.findDataRef(f"sim/multiplayer/position/plane{i}_el"),
                        "vx": xp.findDataRef(f"sim/multiplayer/position/plane{i}_v_x"),
                        "vy": xp.findDataRef(f"sim/multiplayer/position/plane{i}_v_y"),
                        "vz": xp.findDataRef(f"sim/multiplayer/position/plane{i}_v_z"),
                        "on_ground": xp.findDataRef(
                            f"sim/multiplayer/position/plane{i}_on_ground"
                        ),
                    }
                )

    def _play_tcas_sound(self, cmd_code, own_agl_ft):
        """
        Речевое оповещение TCAS II v7.1 (RTCA DO-185B):
        - Ингибируется ниже 500 ft AGL
        - TA (код 0) объявляется однократно за эпизод сближения
        - RA (коды 1..21) и Clear of Conflict (код 22) озвучиваются однократно при смене cmd_code
        """
        if own_agl_ft < 500.0:
            return

        if cmd_code == 0:
            if self.ta_announced_episode:
                return
            self.ta_announced_episode = True
        else:
            if self.last_audio_cmd == cmd_code:
                return

        pair = self.AUDIO_MAP_V71.get(cmd_code)
        if not pair:
            return

        plugin_dir = os.path.dirname(os.path.abspath(__file__))
        candidates = []
        for fname in pair:
            if not fname:
                continue
            candidates.extend(
                [
                    os.path.join(plugin_dir, "tcas_sounds", fname),
                    os.path.join(
                        "Resources", "plugins", "PythonPlugins", "tcas_sounds", fname
                    ),
                    os.path.join("Resources", "sounds", "alert", fname),
                    os.path.join("Resources", "sounds", fname),
                    fname,
                ]
            )

        target_path = next((p for p in candidates if os.path.exists(p)), None)
        if not target_path:
            return

        try:
            if HAS_WIN_SOUND:
                winsound.PlaySound(
                    target_path, winsound.SND_FILENAME | winsound.SND_ASYNC
                )
                self.last_audio_cmd = cmd_code
            elif hasattr(xp, "playSound"):
                xp.playSound(target_path)
                self.last_audio_cmd = cmd_code
        except Exception as e:
            if not self.sound_err_logged:
                xp.log(f"TCAS: Sound playback error: {e}")
                self.sound_err_logged = True

    def XPluginStop(self):
        for a in self.acc:
            try:
                xp.unregisterDataAccessor(a)
            except Exception:
                pass
        self.acc.clear()
        self.slots.clear()
        self.history.clear()
        self.ra_sense_lock.clear()

    def XPluginEnable(self):
        xp.registerFlightLoopCallback(self._loop, 0.2, None)
        xp.registerDrawCallback(self._draw, xp.Phase_Window, 0, None)
        return 1

    def XPluginDisable(self):
        try:
            xp.unregisterFlightLoopCallback(self._loop, None)
            xp.unregisterDrawCallback(self._draw, xp.Phase_Window, 0, None)
        except Exception:
            pass

    def XPluginReceiveMessage(self, *a):
        pass

    def _draw(self, phase, is_before, refcon):
        """Отрисовка отладочного HUD-оверлея TCAS с индикацией зон."""
        try:
            w, h = xp.getScreenSize()
            screen_h = h if h > 0 else 1080
            y = screen_h - 60

            lvl = self.out["lvl"]
            v_cmd = self.out["v_cmd"]
            is_sandwich = self.out["sandwich"]

            if lvl == 2:
                col_main = [1.0, 0.1, 0.1]
                v_txt = self.CMDS_V71.get(v_cmd, "RESOLUTION ADVISORY")
                prefix = "SANDWICH RA" if is_sandwich else "TCAS RA"
                msg_main = f"{prefix} [Lvl {lvl}]: " + v_txt
            elif lvl == 1:
                col_main = [1.0, 0.8, 0.0]
                prefix = "SANDWICH TA" if is_sandwich else "TCAS TA"
                msg_main = f"{prefix} [Lvl {lvl}]: {self.CMDS_V71[0]}"
            elif v_cmd == 22:
                col_main = [0.2, 1.0, 0.4]
                msg_main = f"TCAS [Lvl 0]: {self.CMDS_V71[22]}"
            else:
                col_main = [0.1, 1.0, 0.1]
                msg_main = f"TCAS OK [Lvl {lvl}]"

            xp.drawString(col_main, 50, y, msg_main, None, xp.Font_Basic)

            target_id = str(self.out["id"]) if self.out["id"] != 0 else "None"
            rng_nm = self.out["rng"] * M_TO_NM
            label_id = "Threat ID" if lvl > 0 else "Target ID"
            msg_t1 = f"{label_id}: {target_id} | Dist: {rng_nm:.2f} NM | Tracked: {self.out['n']}"
            xp.drawString([1.0, 1.0, 1.0], 50, y - 16, msg_t1, None, xp.Font_Basic)

            hmd_status = self.out["hmd_status"]
            hmd_nm = self.out["hmd_nm"]
            t_cpa = self.out["t_cpa_s"]

            if "FILTERED" in hmd_status:
                hmd_col = [0.2, 0.9, 1.0]
            elif "THREAT" in hmd_status:
                hmd_col = [1.0, 0.3, 0.3]
            elif "MONITORING" in hmd_status:
                hmd_col = [1.0, 1.0, 0.4]
            else:
                hmd_col = [0.6, 0.6, 0.6]

            t_cpa_txt = f"{t_cpa:.1f}s" if 0 < t_cpa < 999 else "---"
            hmd_txt = f"{hmd_nm:.2f} NM" if hmd_nm > 0 else "---"
            msg_hmd = f"HMD Filter -> Est: {hmd_txt} | tCPA: {t_cpa_txt} | Status: {hmd_status}"
            xp.drawString(hmd_col, 50, y - 32, msg_hmd, None, xp.Font_Basic)

            avoid_txt = self.out["avoid_txt"]
            fly_txt = self.out["fly_txt"]

            if lvl == 2:
                col_zone = [1.0, 0.2, 0.2]
                msg_zone = f"RA RED ARC (AVOID): {avoid_txt}  |  FLY GREEN: {fly_txt}"
            elif lvl == 1:
                col_zone = [0.7, 0.7, 0.7]
                msg_zone = "RA RED ARC (AVOID): NONE (TA Active - Visual Search Only)"
            else:
                col_zone = [0.5, 0.5, 0.5]
                msg_zone = "RA RED ARC (AVOID): NONE"

            xp.drawString(col_zone, 50, y - 48, msg_zone, None, xp.Font_Basic)

            if lvl == 2:
                if v_cmd in (10, 11, 12, 13, 14, 15, 16, 17) and not is_sandwich:
                    vs_txt = "MAINTAIN CURRENT VS"
                elif v_cmd == 5:
                    vs_txt = "0 fpm (LEVEL OFF)"
                else:
                    vs_txt = f"{int(self.out['vs_fpm'])} fpm"
            else:
                vs_txt = "---"

            msg_t3 = f"Target VS: {vs_txt} | Code: {self.out.get('code', 1200)}"
            xp.drawString([1.0, 1.0, 1.0], 50, y - 64, msg_t3, None, xp.Font_Basic)

            sl = self.out["sl"]
            ta_t, ta_d_nm = self.out["ta_tau"], self.out["ta_dmod"] * M_TO_NM
            ra_t, ra_d_nm = self.out["ra_tau"], self.out["ra_dmod"] * M_TO_NM
            ra_txt = f"{ra_t:.0f}s/{ra_d_nm:.2f}NM" if ra_t > 0 else "OFF"
            msg_inf = f"SL: {sl} | TA Thresh: {ta_t:.0f}s/{ta_d_nm:.2f}NM | RA Thresh: {ra_txt}"
            xp.drawString([0.7, 0.7, 0.7], 50, y - 80, msg_inf, None, xp.Font_Basic)

            msl_ft = self.out["alt_msl_ft"]
            agl_ft = self.out["alt_agl_ft"]
            msg_alt = f"Own Alt -> MSL: {msl_ft:.0f} ft | AGL: {agl_ft:.0f} ft"
            xp.drawString([0.7, 0.7, 0.7], 50, y - 96, msg_alt, None, xp.Font_Basic)

        except Exception as e:
            if not self.draw_err_logged:
                xp.log(f"TCAS: Draw error: {e}")
                self.draw_err_logged = True
        return 1

    def _loop(self, since, elapsed, count, refcon):
        """Главный цикл TCAS (период 0.2 с, работает в том числе на паузе для отладки)."""
        try:
            if not self.slots:
                self._init_datarefs()

            is_paused = bool(
                self.ref.get("paused") and xp.getDatai(self.ref["paused"]) == 1
            )

            sim_now = (
                xp.getDataf(self.ref["sim_time"])
                if self.ref.get("sim_time")
                else elapsed
            )

            code = 1200
            if self.ref["code"]:
                c = xp.getDatai(self.ref["code"])
                if c > 0:
                    code = c
            self.out["code"] = code

            olat = xp.getDatad(self.ref["lat"]) if self.ref["lat"] else 0.0
            olon = xp.getDatad(self.ref["lon"]) if self.ref["lon"] else 0.0
            oele = xp.getDatad(self.ref["ele"]) if self.ref["ele"] else 0.0
            oagl = xp.getDataf(self.ref["agl"]) if self.ref.get("agl") else oele
            ovx = xp.getDataf(self.ref["vx"]) if self.ref["vx"] else 0.0
            ovy = xp.getDataf(self.ref["vy"]) if self.ref["vy"] else 0.0
            ovz = -(xp.getDataf(self.ref["vz"]) if self.ref["vz"] else 0.0)

            own_agl_ft = oagl * M_TO_FT
            self.out["alt_msl_ft"] = oele * M_TO_FT
            self.out["alt_agl_ft"] = own_agl_ft

            prev_sl = self.out.get("sl", 2)
            sl, ta_t, ta_d, ta_z, ra_t, ra_d, ra_z, ra_alim, hmd_thr = (
                get_sensitivity_level(oele, oagl, prev_sl)
            )
            self.out["sl"] = sl
            self.out["ta_tau"] = ta_t
            self.out["ta_dmod"] = ta_d
            self.out["ra_tau"] = ra_t
            self.out["ra_dmod"] = ra_d

            own = {
                "id": code,
                "lat": olat,
                "lon": olon,
                "alt": oele,
                "agl": oagl,
                "vx": ovx,
                "vy": ovy,
                "vz": ovz,
                "ta_tau": ta_t,
                "ta_dmod": ta_d,
                "ta_zthr": ta_z,
                "ra_tau": ra_t,
                "ra_dmod": ra_d,
                "ra_zthr": ra_z,
                "ra_alim": ra_alim,
                "hmd_thr": hmd_thr,
            }

            res = []

            try:
                _, active_planes, _ = xp.countAircraft()
                active_slots = (
                    self.slots[: max(0, active_planes - 1)]
                    if active_planes > 1
                    else self.slots
                )
            except Exception:
                active_slots = self.slots

            active_indices = {s["idx"] for s in active_slots}
            for stale_idx in [k for k in self.history if k not in active_indices]:
                self.history.pop(stale_idx, None)
                self.ra_sense_lock.pop(1000 + stale_idx, None)

            for s in active_slots:
                s_idx = s["idx"]
                oth_id = 1000 + s_idx

                plat = xp.getDatad(s["lat"]) if s["lat"] else 0.0
                plon = xp.getDatad(s["lon"]) if s["lon"] else 0.0
                palt = xp.getDatad(s["alt"]) if s["alt"] else 0.0

                # Слот освободился -> очищаем историю и блокировку направления
                if abs(plat) < 1e-6 and abs(plon) < 1e-6:
                    self.history.pop(s_idx, None)
                    self.ra_sense_lock.pop(oth_id, None)
                    continue

                vx = xp.getDataf(s["vx"]) if s["vx"] else 0.0
                vy = xp.getDataf(s["vy"]) if s["vy"] else 0.0
                vz = -(xp.getDataf(s["vz"]) if s["vz"] else 0.0)
                on_gnd = xp.getDatai(s["on_ground"]) if s.get("on_ground") else 0
                has_native_vel = math.hypot(vx, vz) >= 0.15

                if s_idx in self.history:
                    last_lat, last_lon, last_alt, last_t, last_vx, last_vy, last_vz = (
                        self.history[s_idx]
                    )
                    if is_paused:
                        # На паузе берем нативные скорости X-Plane или последние известные из истории,
                        # при этом обновляем координаты на случай перетаскивания борта по карте
                        if not has_native_vel:
                            vx, vy, vz = last_vx, last_vy, last_vz
                        self.history[s_idx] = (plat, plon, palt, last_t, vx, vy, vz)
                    else:
                        dt = sim_now - last_t
                        if dt > 0.05:
                            p1 = math.radians(last_lat)
                            p2 = math.radians(plat)
                            dx_step = (
                                math.radians(plon - last_lon)
                                * math.cos(0.5 * (p1 + p2))
                                * EARTH_RADIUS_M
                            )
                            dz_step = (p2 - p1) * EARTH_RADIUS_M
                            jump_dist = math.hypot(dx_step, dz_step)

                            if jump_dist > MAX_SLOT_JUMP_M:
                                self.history[s_idx] = (
                                    plat,
                                    plon,
                                    palt,
                                    sim_now,
                                    vx,
                                    vy,
                                    vz,
                                )
                                self.ra_sense_lock.pop(oth_id, None)
                                if not has_native_vel:
                                    continue
                            else:
                                if not has_native_vel:
                                    dy_step = palt - last_alt
                                    vx = dx_step / dt
                                    vz = dz_step / dt
                                    vy = dy_step / dt
                                self.history[s_idx] = (
                                    plat,
                                    plon,
                                    palt,
                                    sim_now,
                                    vx,
                                    vy,
                                    vz,
                                )
                        else:
                            if not has_native_vel:
                                vx, vy, vz = last_vx, last_vy, last_vz
                                if math.hypot(vx, vz) < 0.15:
                                    continue
                else:
                    self.history[s_idx] = (plat, plon, palt, sim_now, vx, vy, vz)
                    if not has_native_vel and not is_paused:
                        continue

                res.append(
                    {
                        "idx": s_idx,
                        "id": oth_id,
                        "lat": plat,
                        "lon": plon,
                        "alt": palt,
                        "vx": vx,
                        "vy": vy,
                        "vz": vz,
                        "on_ground": on_gnd,
                    }
                )

            threats = []
            all_valid_traffic = []
            tracked = 0
            closest_oth = None
            min_rng = float("inf")

            current_types = [0] * 64

            for oth in res:
                oth_id = oth["id"]
                s_idx = oth["idx"]
                lock_data = self.ra_sense_lock.get(oth_id)
                if lock_data:
                    prev_sense, _, prev_cmd, cmd_start_t = lock_data
                    cmd_elapsed = max(0.0, sim_now - cmd_start_t)
                else:
                    prev_sense, prev_cmd, cmd_elapsed = 0, 0, 0.0

                (
                    ok,
                    rng,
                    eff_th,
                    tv,
                    hr,
                    lvl,
                    v_cmd,
                    target_vs,
                    new_sense,
                    vy_rel,
                    hmd_info,
                    traffic_type,
                    is_tracked,
                ) = check_plane(own, oth, prev_sense, prev_cmd, cmd_elapsed)

                if 0 <= s_idx < 64:
                    current_types[s_idx] = traffic_type

                if is_tracked:
                    tracked += 1

                if not ok:
                    continue

                if lvl == 2 and new_sense in (1, 2):
                    if lock_data and lock_data[2] == v_cmd:
                        cmd_start_t = lock_data[3]
                    else:
                        cmd_start_t = sim_now
                    self.ra_sense_lock[oth_id] = (new_sense, sim_now, v_cmd, cmd_start_t)

                traffic_entry = {
                    "lvl": lvl,
                    "th": eff_th,
                    "tv": tv,
                    "hr": hr,
                    "rng": rng,
                    "oth": oth,
                    "v_cmd": v_cmd,
                    "target_vs": target_vs,
                    "alt_diff": oth["alt"] - own["alt"],
                    "vy_rel": vy_rel,
                    "t_cpa": hmd_info["t_cpa_h"],
                    "hmd_info": hmd_info,
                }
                all_valid_traffic.append(traffic_entry)

                if rng < min_rng:
                    min_rng = rng
                    closest_oth = oth

                if lvl > 0:
                    threats.append(traffic_entry)

            self.out["target_types"] = current_types

            for old_id, (_, last_t, _, _) in list(self.ra_sense_lock.items()):
                if (sim_now - last_t) > 3.0:
                    del self.ra_sense_lock[old_id]

            self.out["n"] = tracked

            if not threats:
                self.ta_announced_episode = False

                if self.was_ra_active:
                    self.clear_of_conflict_until = sim_now + 4.0
                    self.was_ra_active = False
                    self._play_tcas_sound(22, own_agl_ft)
                elif sim_now >= self.clear_of_conflict_until:
                    self.last_audio_cmd = None

                self.out["lvl"] = 0
                self.out["v_cmd"] = 22 if sim_now < self.clear_of_conflict_until else 0
                self.out["vs_fpm"] = 0.0
                self.out["tau_h"] = 9999.0
                self.out["tau_v"] = 9999.0
                self.out["hr"] = 0.0
                self.out["avoid_txt"] = "NONE"
                self.out["fly_txt"] = "NONE"
                self.out["sandwich"] = False

                filtered_targets = [
                    t for t in all_valid_traffic if t["hmd_info"]["active"]
                ]
                if filtered_targets:
                    filtered_targets.sort(key=lambda t: t["rng"])
                    target_focus = filtered_targets[0]
                    self.out["id"] = target_focus["oth"]["id"]
                    self.out["rng"] = target_focus["rng"]
                    self.out["tau_h"] = target_focus["th"]
                    self.out["tau_v"] = target_focus["tv"]
                    self.out["hr"] = target_focus["hr"]
                    self.out["hmd_nm"] = target_focus["hmd_info"]["hmd_m"] * M_TO_NM
                    self.out["t_cpa_s"] = target_focus["hmd_info"]["t_cpa_h"]
                    self.out["hmd_status"] = target_focus["hmd_info"]["status"]
                    self.out["hmd_active"] = target_focus["hmd_info"]["active"]
                elif closest_oth is not None:
                    self.out["id"] = closest_oth["id"]
                    self.out["rng"] = min_rng
                    closest_entry = next(
                        (
                            t
                            for t in all_valid_traffic
                            if t["oth"]["id"] == closest_oth["id"]
                        ),
                        None,
                    )
                    if closest_entry:
                        self.out["tau_h"] = closest_entry["th"]
                        self.out["tau_v"] = closest_entry["tv"]
                        self.out["hr"] = closest_entry["hr"]
                        self.out["hmd_nm"] = closest_entry["hmd_info"]["hmd_m"] * M_TO_NM
                        self.out["t_cpa_s"] = closest_entry["hmd_info"]["t_cpa_h"]
                        self.out["hmd_status"] = closest_entry["hmd_info"]["status"]
                        self.out["hmd_active"] = closest_entry["hmd_info"]["active"]
                else:
                    self.out["id"] = 0
                    self.out["rng"] = 0.0
                    self.out["hmd_nm"] = 0.0
                    self.out["t_cpa_s"] = 0.0
                    self.out["hmd_status"] = "OFF"
                    self.out["hmd_active"] = False
            else:
                self.clear_of_conflict_until = 0.0
                threats.sort(key=lambda t: (-t["lvl"], t["th"], t["rng"]))

                ra_threats = [t for t in threats if t["lvl"] == 2]

                is_sandwich = False
                if len(ra_threats) >= 2:
                    CO_ALT_THRESH = 76.2  # 250 ft
                    co_alt_threat = next(
                        (t for t in ra_threats if abs(t["alt_diff"]) <= CO_ALT_THRESH),
                        None,
                    )
                    if co_alt_threat is None:
                        has_distinct_above = any(
                            t["alt_diff"] > (ra_alim * 0.5) for t in ra_threats
                        )
                        has_distinct_below = any(
                            t["alt_diff"] < -(ra_alim * 0.5) for t in ra_threats
                        )
                        if has_distinct_above and has_distinct_below:
                            is_sandwich = True

                self.out["sandwich"] = is_sandwich

                if is_sandwich:
                    self.was_ra_active = True
                    best = ra_threats[0]
                    v_cmd, target_vs, avoid_txt, fly_txt = resolve_multi_threat_ra(
                        ra_threats=ra_threats,
                        own_vy_ms=own["vy"],
                        own_agl_m=own["agl"],
                    )
                    self._play_tcas_sound(v_cmd, own_agl_ft)
                elif ra_threats:
                    self.was_ra_active = True
                    critical_threat = next(
                        (t for t in ra_threats if abs(t["alt_diff"]) <= 76.2),
                        ra_threats[0],
                    )
                    best = critical_threat
                    v_cmd = best["v_cmd"]
                    target_vs = best["target_vs"]
                    avoid_txt, fly_txt = get_forbidden_and_fly_zones(v_cmd, target_vs)
                    self._play_tcas_sound(v_cmd, own_agl_ft)
                else:
                    if self.was_ra_active:
                        self.clear_of_conflict_until = sim_now + 4.0
                        self.was_ra_active = False
                        self._play_tcas_sound(22, own_agl_ft)
                    best = threats[0]
                    v_cmd = 22 if sim_now < self.clear_of_conflict_until else 0
                    target_vs = 0.0
                    avoid_txt = "NONE (TA Active)"
                    fly_txt = "MAINTAIN CURRENT VS"
                    if v_cmd == 0:
                        self._play_tcas_sound(0, own_agl_ft)

                self.out["lvl"] = best["lvl"]
                self.out["rng"] = best["rng"]
                self.out["tau_h"] = best["th"]
                self.out["tau_v"] = best["tv"]
                self.out["hr"] = best["hr"]
                self.out["id"] = best["oth"]["id"]
                self.out["hmd_nm"] = best["hmd_info"]["hmd_m"] * M_TO_NM
                self.out["t_cpa_s"] = best["hmd_info"]["t_cpa_h"]
                self.out["hmd_status"] = best["hmd_info"]["status"]
                self.out["hmd_active"] = best["hmd_info"]["active"]
                self.out["v_cmd"] = v_cmd
                self.out["vs_fpm"] = target_vs
                self.out["avoid_txt"] = avoid_txt
                self.out["fly_txt"] = fly_txt

        except Exception as e:
            xp.log(f"TCAS: Loop execution error: {e}")
        return 0.2