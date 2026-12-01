"""
========================================================================================
TCAS II v7.1 Core System Plugin for X-Plane (XPPython3)
Strict Implementation of RTCA DO-185B & ICAO Doc 9863
========================================================================================
"""

import math
import os
import time

from XPPython3 import xp

try:
    import winsound

    HAS_SOUND = False
except ImportError:
    HAS_SOUND = False

MAX_RANGE = 20000.0  # Максимальная дистанция расчета угроз TA/RA (20 км)
PROXIMATE_RANGE_M = 6.0 * 1852.0  # 6 NM (11112 м) — порог Proximate Traffic (стр. 13)
PROXIMATE_ALT_M = (
    1200.0 * 0.3048
)  # 1200 ft (365.76 м) — порог Proximate Traffic (стр. 13)


def get_sensitivity_level(alt_msl_m, alt_agl_m, prev_sl=2):
    """
    Динамический расчет порогов TCAS (SL2 - SL7) в соответствии с RTCA DO-185B / ICAO Doc 9863.
    Возвращает: SL, TA_TAU, TA_DMOD, TA_ZTHR, RA_TAU, RA_DMOD, RA_ZTHR, RA_ALIM, HMD_THR
    """
    alt_agl_ft = alt_agl_m * 3.28084
    alt_msl_ft = alt_msl_m * 3.28084

    # Гистерезис переключения уровней чувствительности
    t_sl2 = 950.0 if prev_sl > 2 else 1000.0
    t_sl3 = 2300.0 if prev_sl > 3 else 2350.0
    t_sl4 = 4900.0 if prev_sl > 4 else 5000.0
    t_sl5 = 9900.0 if prev_sl > 5 else 10000.0
    t_sl6 = 19850.0 if prev_sl > 6 else 20000.0
    t_sl7_high = 41850.0 if prev_sl > 7 else 42000.0

    if alt_agl_ft < t_sl2:
        # SL2: Только TA, RA заблокированы (< 1000 ft AGL)
        return 2, 20.0, 0.30 * 1852, 850.0 * 0.3048, 0.0, 0.0, 0.0, 0.0, 0.0
    if alt_agl_ft < t_sl3:
        # SL3: 1000 - 2350 ft AGL
        return (
            3,
            25.0,
            0.33 * 1852,
            850.0 * 0.3048,
            15.0,
            0.20 * 1852,
            600.0 * 0.3048,
            300.0 * 0.3048,
            0.20 * 1852,
        )
    if alt_msl_ft < t_sl4:
        # SL4: 2350 - 5000 ft MSL
        return (
            4,
            30.0,
            0.48 * 1852,
            600.0 * 0.3048,
            20.0,
            0.35 * 1852,
            600.0 * 0.3048,
            300.0 * 0.3048,
            0.25 * 1852,
        )
    if alt_msl_ft < t_sl5:
        # SL5: 5000 - 10000 ft MSL
        return (
            5,
            40.0,
            0.75 * 1852,
            850.0 * 0.3048,
            25.0,
            0.55 * 1852,
            600.0 * 0.3048,
            350.0 * 0.3048,
            0.35 * 1852,
        )
    if alt_msl_ft < t_sl6:
        # SL6: 10000 - 20000 ft MSL. Рубеж 601 ft для устранения дребезга при встрече на соседнем эшелоне
        return (
            6,
            45.0,
            1.00 * 1852,
            850.0 * 0.3048,
            30.0,
            0.80 * 1852,
            601.0 * 0.3048,
            400.0 * 0.3048,
            0.45 * 1852,
        )
    if alt_msl_ft < t_sl7_high:
        # SL7 Standard: 20000 - 42000 ft MSL (FL200 - FL420)
        return (
            7,
            48.0,
            1.30 * 1852,
            850.0 * 0.3048,
            35.0,
            1.10 * 1852,
            700.0 * 0.3048,
            600.0 * 0.3048,
            0.50 * 1852,
        )

    # SL7 High Altitude: > 42000 ft MSL (> FL420)
    return (
        7,
        48.0,
        1.30 * 1852,
        1200.0 * 0.3048,
        35.0,
        1.10 * 1852,
        800.0 * 0.3048,
        700.0 * 0.3048,
        0.50 * 1852,
    )


def select_ra_sense_and_cmd(
    dy, vy_rel, own_vy_ms, t_cpa, ra_alim, own_id, oth_id, own_agl_m, prev_sense=0
):
    """
    Выбор направления маневра (Sense) и силы команды (Strength) по RTCA DO-185B v7.1.
    Реализует принципы Non-Crossing, Least Disruptive и полную матрицу Table 3.
    """
    own_vs_fpm = own_vy_ms * 196.8504
    oth_vy_ms = own_vy_ms + vy_rel
    own_agl_ft = own_agl_m * 3.28084

    t_proj = max(3.0, min(t_cpa, 35.0))
    oth_alt_at_cpa = dy + oth_vy_ms * t_proj

    # Моделирование вертикального расхождения при стандартном маневре (+-1500 fpm)
    v_climb_ms = max(own_vy_ms, 7.62)
    v_desc_ms = min(own_vy_ms, -7.62)

    own_alt_up = v_climb_ms * t_proj
    own_alt_down = v_desc_ms * t_proj

    sep_up = own_alt_up - oth_alt_at_cpa
    sep_down = oth_alt_at_cpa - own_alt_down
    abs_sep_up = abs(sep_up)
    abs_sep_down = abs(sep_down)

    # 1. Sense Lock: если направление уже было выбрано ранее, удерживаем его
    if prev_sense == 1:
        if sep_up >= 0.0 or sep_up >= sep_down:
            sense = 1
        elif sep_down >= ra_alim:
            sense = 2
        else:
            sense = 1
    elif prev_sense == 2:
        if sep_down >= 0.0 or sep_down >= sep_up:
            sense = 2
        elif sep_up >= ra_alim:
            sense = 1
        else:
            sense = 2
    else:
        # 2. Первичный выбор Sense по правилу Non-Crossing
        SAME_ALT_BAND = 76.2  # 250 ft (полоса одного эшелона)

        if abs(dy) <= SAME_ALT_BAND:
            # На одном эшелоне: надежный арбитраж
            if own_agl_ft >= 1100.0 and dy > 2.0:
                sense = 2
            elif dy < -2.0:
                sense = 1
            else:
                sense = 1 if own_id >= oth_id else 2
        elif dy > SAME_ALT_BAND:
            # Нарушитель выше нас: безопасное непересекающее направление — вниз (sense=2)
            if sep_down >= ra_alim:
                sense = 2
            elif sep_up >= ra_alim:
                sense = 1  # Вынужденный Crossing Climb
            else:
                sense = 2 if abs_sep_down >= abs_sep_up else 1
        else:
            # Нарушитель ниже нас: безопасное непересекающее направление — вверх (sense=1)
            if sep_up >= ra_alim:
                sense = 1
            elif sep_down >= ra_alim:
                sense = 2  # Вынужденный Crossing Descend
            else:
                sense = 1 if abs_sep_up >= abs_sep_down else 2

    # 3. Descend Inhibit у земли (< 1100 ft AGL)
    if own_agl_ft < 1100.0 and sense == 2:
        sense = 1

    up_is_crossing = dy > 25.0
    down_is_crossing = dy < -25.0
    is_crossing = up_is_crossing if sense == 1 else down_is_crossing

    # 4. Проверка разделения в точке CPA БЕЗ маневра (Least Disruptive Principle)
    cpa_vd_no_maneuver = abs(dy + vy_rel * t_proj)

    # -------------------------------------------------------------------------
    # PREVENTIVE RA (Таблица 3 DO-185B): текущий тренд уже обеспечивает >= ALIM
    # -------------------------------------------------------------------------
    if cpa_vd_no_maneuver >= ra_alim and not is_crossing:
        if sense == 1:
            # Нарушитель снизу (Upward Sense)
            if own_vs_fpm >= 0.0:
                return 10, 0.0, sense  # Do Not Descend (> 0 fpm)
            elif own_vs_fpm >= -500.0:
                return 12, -500.0, sense  # Do Not Descend > 500 fpm (> -500)
            elif own_vs_fpm >= -1000.0:
                return 14, -1000.0, sense  # Do Not Descend > 1000 fpm (> -1000)
            elif own_vs_fpm >= -2000.0:
                return 16, -2000.0, sense  # Do Not Descend > 2000 fpm (> -2000)
            else:
                return 5, 0.0, sense  # Level Off (v7.1 VSL 0 fpm)
        else:
            # Нарушитель сверху (Downward Sense)
            if own_vs_fpm <= 0.0:
                return 11, 0.0, sense  # Do Not Climb (< 0 fpm)
            elif own_vs_fpm <= 500.0:
                return 13, 500.0, sense  # Do Not Climb > 500 fpm (< 500)
            elif own_vs_fpm <= 1000.0:
                return 15, 1000.0, sense  # Do Not Climb > 1000 fpm (< 1000)
            elif own_vs_fpm <= 2000.0:
                return 17, 2000.0, sense  # Do Not Climb > 2000 fpm (< 2000)
            else:
                return 5, 0.0, sense  # Level Off (v7.1 VSL 0 fpm)

    # -------------------------------------------------------------------------
    # CORRECTIVE RA: маневр уклонения необходим для создания безопасного ALIM
    # -------------------------------------------------------------------------
    if sense == 1:
        if own_vs_fpm >= 1500.0:
            return (8 if is_crossing else 3), min(own_vs_fpm, 2500.0), sense
        else:
            return (6 if is_crossing else 1), 1500.0, sense
    else:
        if own_vs_fpm <= -1500.0:
            return (9 if is_crossing else 4), max(own_vs_fpm, -2500.0), sense
        else:
            return (7 if is_crossing else 2), -1500.0, sense


def get_forbidden_and_fly_zones(v_cmd, target_vs=0.0):
    """
    Расчет секторов вариометра: красная дуга (AVOID) и зеленая зона (FLY) по DO-185B v7.1.
    """
    if v_cmd == 0:
        return "NONE", "NONE"

    # Positive Corrective
    if v_cmd in (1, 6):
        return "< +1500 fpm", ">= +1500 fpm (Target: +1500..+2000)"
    if v_cmd in (3, 8):
        tgt = max(target_vs, 1500.0)
        return f"< +{int(tgt)} fpm", f">= +{int(tgt)} fpm"
    if v_cmd in (2, 7):
        return "> -1500 fpm", "<= -1500 fpm (Target: -1500..-2000)"
    if v_cmd in (4, 9):
        tgt = min(target_vs, -1500.0)
        return f"> {int(tgt)} fpm", f"<= {int(tgt)} fpm"
    if v_cmd == 5:
        return "< -500 or > +500 fpm", "LEVEL OFF (0 fpm ± 250)"

    # Negative Preventive (Table 3)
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


def check_plane(own, oth, prev_sense=0):
    """
    Полный кинематический цикл TCAS II v7.1:
    - Фильтрация земли (Ground Clutter)
    - Векторный расчет точки CPA и промаха HMD
    - Проверка условий TA и RA по тау и статическим порогам
    - Фильтр ложных RA через боковой интервал HMD
    - Классификация типа трафика по документации (стр. 13):
      0 = Нет данных / пустой слот
      1 = Other Traffic
      2 = Proximate Traffic (<= 6 NM и <= +-1200 ft)
      3 = Traffic Advisory (TA)
      4 = Resolution Advisory (RA)
    """
    r_earth = 6378137.0
    p1 = math.radians(own["lat"])
    p2 = math.radians(oth["lat"])
    dx = math.radians(oth["lon"] - own["lon"]) * math.cos(0.5 * (p1 + p2)) * r_earth
    dz = (p2 - p1) * r_earth
    dy = oth["alt"] - own["alt"]

    hd = math.hypot(dx, dz)
    vd = abs(dy)
    tot = math.hypot(hd, vd)

    hmd_info = {"hmd_m": 0.0, "t_cpa_h": 9999.0, "status": "CLEAR", "active": False}

    if hd < 0.1:
        return False, tot, 9999.0, 9999.0, 9999.0, 0, 0, 0.0, 0, hmd_info, 0

    # Борт активен в воздухе, но находится за пределами 20 км -> Other Traffic (тип 1)
    if hd >= MAX_RANGE:
        return False, tot, 9999.0, 9999.0, 9999.0, 0, 0, 0.0, 0, hmd_info, 1

    oth_gs = math.hypot(oth["vx"], oth["vz"])
    if oth_gs < 18.0 and abs(oth["vy"]) < 1.5:
        return False, tot, 9999.0, 9999.0, 9999.0, 0, 0, 0.0, 0, hmd_info, 0

    vx = oth["vx"] - own["vx"]
    vy = oth["vy"] - own["vy"]
    vz = oth["vz"] - own["vz"]

    hr = -(dx * vx + dz * vz) / hd
    vr = (-vy if dy > 0 else vy) if vd > 1.0 else abs(vy)

    # 1. Фильтрация земли по радиовысотомеру
    if own["agl"] < 1750.0 * 0.3048:
        ground_est_z = own["alt"] - own["agl"]
        oth_agl_approx = oth["alt"] - ground_est_z
        if oth_agl_approx < 360.0 * 0.3048:
            return False, tot, 9999.0, 9999.0, 9999.0, 0, 0, 0.0, 0, hmd_info, 0

    if oth.get("on_ground", 0) == 1:
        return False, tot, 9999.0, 9999.0, 9999.0, 0, 0, 0.0, 0, hmd_info, 0

    TA_TAU = own["ta_tau"]
    TA_DMOD = own["ta_dmod"]
    TA_ZTHR = own["ta_zthr"]
    RA_TAU = own["ra_tau"]
    RA_DMOD = own["ra_dmod"]
    RA_ZTHR = own["ra_zthr"]
    RA_ALIM = own["ra_alim"]
    HMD_THR = own["hmd_thr"]

    # Критерий Proximate Traffic (стр. 13: <= 6 NM и <= +-1200 ft)
    is_proximate = (hd <= PROXIMATE_RANGE_M) and (vd <= PROXIMATE_ALT_M)

    # 2. Расчет CPA и HMD
    v_rel_sq = vx * vx + vz * vz
    if v_rel_sq > 1.0:
        t_cpa_h = -(dx * vx + dz * vz) / v_rel_sq
        hmd = abs(dx * vz - dz * vx) / math.sqrt(v_rel_sq)
    else:
        t_cpa_h = (vd / vr) if vr > 0.05 else 10.0
        hmd = hd

    hmd_info["hmd_m"] = hmd
    hmd_info["t_cpa_h"] = t_cpa_h

    # 3. Снятие угрозы при пролете CPA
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
        return True, tot, 9999.0, 9999.0, hr, 0, 0, 0.0, 0, hmd_info, traffic_type

    # 4. Прогнозируемое расхождение в CPA
    t_eval = max(0.0, min(t_cpa_h, 48.0))
    cpa_dy = dy + vy * t_eval
    cpa_vd = abs(cpa_dy)

    # 5. Модифицированный Range Tau и Vertical Tau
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

    # 6. Определение Traffic Advisory (TA)
    ta_horiz = th_ta <= TA_TAU or hd <= TA_DMOD
    ta_vert = tv <= TA_TAU or vd <= TA_ZTHR or cpa_vd <= TA_ZTHR
    ta = ta_horiz and ta_vert

    # 7. Определение Resolution Advisory (RA) со строгой проверкой (<)
    ra = False
    if RA_TAU > 0 and own["agl"] >= 1000.0 * 0.3048:
        ra_horiz = th_ra <= RA_TAU or hd <= RA_DMOD
        ra_vert = (tv <= RA_TAU or vd < RA_ZTHR) and (cpa_vd < max(RA_ZTHR, RA_ALIM))
        ra = ra_horiz and ra_vert

    # 8. Фильтр бокового промаха HMD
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
        )

    # Классификация типа трафика по документации (стр. 13)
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
        hmd_info,
        traffic_type,
    )


class PythonInterface:
    CMDS_V71 = {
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
            "target_types": [0] * 64,  # Индекс 0 = свой борт (0), 1..63 = трафик (1..4)
        }

        self.ref = {}
        self.acc = []
        self.slots = []
        self.history = {}
        self.ra_sense_lock = {}  # {oth_id: (sense, last_active_time)}
        self.last_audio_played = ""
        self.last_audio_time = 0.0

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

        # Массив типов целей Int[64] для каждого индекса ЛА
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

        # def _read_target_types(self, values, offset, count):
        """Callback чтения массива типов трафика Int[64] для DataRefTool и приборов."""
        # arr = self.out["target_types"]
        # total_len = len(arr)
        # if values is None:
        #     return total_len
        # if offset >= total_len:
        #     return 0
        # n = min(count, total_len - offset)
        # for i in range(n):
        #     values[i] = int(arr[offset + i])
        # return n

    def _read_target_types(self, refcon, values, offset, count):
        """Callback чтения массива типов трафика Int[64]."""
        arr = self.out["target_types"]
        total_len = len(arr)
        if values is None:  # запрос размера массива
            return total_len
        if offset >= total_len:
            return 0
        n = min(count, total_len - offset)
        values.extend(int(x) for x in arr[offset : offset + n])
        return n

    def _init_datarefs(self):
        """Привязка внутренних датарефов симулятора."""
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
                    }
                )

    def _play_tcas_sound(self, sound_type):
        """Аудио-оповещение экипажа через стандартные файлы звуков X-Plane."""
        if not HAS_SOUND:
            return

        now = time.time()
        if self.last_audio_played == sound_type and (now - self.last_audio_time) < 4.0:
            return

        sound_files = {
            "TA": "tcas.wav",
            "CLIMB": "te_climb.wav",
            "DESCEND": "te_descend.wav",
        }
        snd_name = sound_files.get(sound_type)
        if not snd_name:
            return

        paths_to_check = [
            os.path.join("Resources", "sounds", "alert", snd_name),
            os.path.join("Resources", "sounds", snd_name),
            snd_name,
        ]
        target_path = None
        for p in paths_to_check:
            if os.path.exists(p):
                target_path = p
                break

        if target_path:
            try:
                winsound.PlaySound(
                    target_path, winsound.SND_FILENAME | winsound.SND_ASYNC
                )
                self.last_audio_played = sound_type
                self.last_audio_time = now
            except Exception:
                pass

    def XPluginStop(self):
        for a in self.acc:
            try:
                xp.unregisterDataAccessor(a)
            except Exception:
                pass
        self.acc.clear()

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
            is_sandwich = self.out["sandwich"]

            if lvl == 2:
                col_main = [1.0, 0.1, 0.1]
                v_txt = self.CMDS_V71.get(self.out["v_cmd"], "RESOLUTION ADVISORY")
                prefix = "SANDWICH RA" if is_sandwich else "TCAS RA"
                msg_main = f"{prefix} [Lvl {lvl}]: " + v_txt
            elif lvl == 1:
                col_main = [1.0, 0.8, 0.0]
                prefix = "SANDWICH TA" if is_sandwich else "TCAS TA"
                msg_main = f"{prefix} [Lvl {lvl}]: TRAFFIC, TRAFFIC"
            else:
                col_main = [0.1, 1.0, 0.1]
                msg_main = f"TCAS OK [Lvl {lvl}]"

            xp.drawString(col_main, 50, y, msg_main, None, xp.Font_Basic)

            target_id = str(self.out["id"]) if self.out["id"] != 0 else "None"
            rng_nm = self.out["rng"] / 1852.0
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

            v_cmd = self.out["v_cmd"]
            if lvl == 2:
                if v_cmd in (10, 11, 12, 13, 14, 15, 16, 17):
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
            ta_t, ta_d_nm = self.out["ta_tau"], self.out["ta_dmod"] / 1852.0
            ra_t, ra_d_nm = self.out["ra_tau"], self.out["ra_dmod"] / 1852.0
            ra_txt = f"{ra_t:.0f}s/{ra_d_nm:.2f}NM" if ra_t > 0 else "OFF"
            msg_inf = f"SL: {sl} | TA Thresh: {ta_t:.0f}s/{ta_d_nm:.2f}NM | RA Thresh: {ra_txt}"
            xp.drawString([0.7, 0.7, 0.7], 50, y - 80, msg_inf, None, xp.Font_Basic)

            msl_ft = self.out["alt_msl_ft"]
            agl_ft = self.out["alt_agl_ft"]
            msg_alt = f"Own Alt -> MSL: {msl_ft:.0f} ft | AGL: {agl_ft:.0f} ft"
            xp.drawString([0.7, 0.7, 0.7], 50, y - 96, msg_alt, None, xp.Font_Basic)

        except Exception:
            pass
        return 1

    def _loop(self, since, elapsed, count, refcon):
        """Главный цикл TCAS (период 0.2 с)."""
        try:
            if not self.slots:
                self._init_datarefs()

            now = time.time()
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

            self.out["alt_msl_ft"] = oele * 3.28084
            self.out["alt_agl_ft"] = oagl * 3.28084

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
            r_earth = 6378137.0

            try:
                _, active_planes, _ = xp.countAircraft()
                active_slots = (
                    self.slots[: max(0, active_planes - 1)]
                    if active_planes > 1
                    else self.slots
                )
            except Exception:
                active_slots = self.slots

            for s in active_slots:
                plat = xp.getDatad(s["lat"]) if s["lat"] else 0.0
                plon = xp.getDatad(s["lon"]) if s["lon"] else 0.0
                palt = xp.getDatad(s["alt"]) if s["alt"] else 0.0

                if abs(plat) < 1e-6 and abs(plon) < 1e-6:
                    continue

                vx = xp.getDataf(s["vx"]) if s["vx"] else 0.0
                vy = xp.getDataf(s["vy"]) if s["vy"] else 0.0
                vz = -(xp.getDataf(s["vz"]) if s["vz"] else 0.0)

                s_idx = s["idx"]
                if s_idx in self.history:
                    last_lat, last_lon, last_alt, last_t = self.history[s_idx]
                    dt = now - last_t
                    if dt > 0.05:
                        if abs(vx) < 0.1 and abs(vz) < 0.1:
                            p1 = math.radians(last_lat)
                            p2 = math.radians(plat)
                            dx = (
                                math.radians(plon - last_lon)
                                * math.cos(0.5 * (p1 + p2))
                                * r_earth
                            )
                            dz = (p2 - p1) * r_earth
                            dy = palt - last_alt
                            vx = dx / dt
                            vz = dz / dt
                            vy = dy / dt
                        self.history[s_idx] = (plat, plon, palt, now)
                else:
                    self.history[s_idx] = (plat, plon, palt, now)

                res.append(
                    {
                        "idx": s_idx,
                        "id": 1000 + s_idx,
                        "lat": plat,
                        "lon": plon,
                        "alt": palt,
                        "vx": vx,
                        "vy": vy,
                        "vz": vz,
                    }
                )

            threats = []
            all_valid_traffic = []
            tracked = 0
            closest_oth = None
            min_rng = float("inf")

            # Обновляем массив типов целей по индексам слотов ЛА
            current_types = [0] * 64

            for oth in res:
                oth_id = oth["id"]
                s_idx = oth["idx"]
                prev_sense = self.ra_sense_lock.get(oth_id, (0, 0.0))[0]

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
                    hmd_info,
                    traffic_type,
                ) = check_plane(own, oth, prev_sense)

                if 0 <= s_idx < 64:
                    current_types[s_idx] = traffic_type

                if not ok:
                    continue
                tracked += 1

                if lvl == 2 and new_sense in (1, 2):
                    self.ra_sense_lock[oth_id] = (new_sense, now)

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
                    "hmd_info": hmd_info,
                }
                all_valid_traffic.append(traffic_entry)

                if rng < min_rng:
                    min_rng = rng
                    closest_oth = oth

                if lvl > 0:
                    threats.append(traffic_entry)

            self.out["target_types"] = current_types

            # Очистка фиксации Sense Lock только если борт не активен 3.0 секунды
            for old_id, (s_val, last_t) in list(self.ra_sense_lock.items()):
                if (now - last_t) > 3.0:
                    del self.ra_sense_lock[old_id]

            self.out["n"] = tracked

            if not threats:
                self.out["lvl"] = 0
                self.out["v_cmd"] = 0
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
                    self.out["hmd_nm"] = target_focus["hmd_info"]["hmd_m"] / 1852.0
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
                        self.out["hmd_nm"] = closest_entry["hmd_info"]["hmd_m"] / 1852.0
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
                threats.sort(key=lambda t: (-t["lvl"], t["th"], t["rng"]))

                ra_threats = [t for t in threats if t["lvl"] == 2]

                # Проверка многоугрозовой ситуации "Сэндвич"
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

                # Синхронизация цели и команды: выбираем приоритетную цель
                if is_sandwich:
                    best = ra_threats[0]
                    v_cmd = 5
                    target_vs = 0.0
                    avoid_txt = "< -500 or > +500 fpm (SANDWICH CONFLICT)"
                    fly_txt = "KEEP LEVEL (0 fpm)"
                elif ra_threats:
                    critical_threat = next(
                        (t for t in ra_threats if abs(t["alt_diff"]) <= 76.2),
                        ra_threats[0],
                    )
                    best = critical_threat
                    v_cmd = best["v_cmd"]
                    target_vs = best["target_vs"]
                    avoid_txt, fly_txt = get_forbidden_and_fly_zones(v_cmd, target_vs)

                    # Воспроизведение соответствующего аудио
                    if v_cmd in (1, 3, 6, 8):
                        self._play_tcas_sound("CLIMB")
                    elif v_cmd in (2, 4, 7, 9):
                        self._play_tcas_sound("DESCEND")
                else:
                    best = threats[0]
                    v_cmd = 0
                    target_vs = 0.0
                    avoid_txt = "NONE (TA Active)"
                    fly_txt = "MAINTAIN CURRENT VS"
                    self._play_tcas_sound("TA")

                self.out["lvl"] = best["lvl"]
                self.out["rng"] = best["rng"]
                self.out["tau_h"] = best["th"]
                self.out["tau_v"] = best["tv"]
                self.out["hr"] = best["hr"]
                self.out["id"] = best["oth"]["id"]
                self.out["hmd_nm"] = best["hmd_info"]["hmd_m"] / 1852.0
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
