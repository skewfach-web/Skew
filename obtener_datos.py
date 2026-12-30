from datetime import datetime
import json
import os
import time
import requests

API_KEY = os.environ.get("BALLDONTLIE_API_KEY", "TU_API_KEY_AQUI")
BASE_URL = "https://api.balldontlie.io/v1"
TEMPORADA = 2026
ULTIMOS_N_PARTIDOS = 20
JUEGOS_EXCLUIDOS_RECORD = {25248214}

ARCHIVO_CACHE_BOX_SCORES = "box_scores_cache.json"
ARCHIVO_STATS_JUGADORES = "stats_jugadores_2026.json"

HEADERS = {"Authorization": API_KEY}


def pedir_con_paginacion(endpoint, params_base, pausa=0.1):
    """Recorre todas las páginas (cursor o page) de un endpoint de balldontlie."""
    resultados = []
    cursor = None
    pagina = 1

    while True:
        params = dict(params_base)
        params["per_page"] = 100
        if cursor is not None:
            params["cursor"] = cursor
        else:
            params["page"] = pagina

        resp = requests.get(f"{BASE_URL}{endpoint}", headers=HEADERS, params=params, timeout=20)
        if resp.status_code == 429:
            time.sleep(2)
            continue
        if resp.status_code != 200:
            raise RuntimeError(f"Error {resp.status_code} en {endpoint}: {resp.text}")

        payload = resp.json()
        lote = payload.get("data", [])
        if not lote:
            break

        resultados.extend(lote)
        meta = payload.get("meta", {})
        next_cursor = meta.get("next_cursor")

        if next_cursor is not None:
            cursor = next_cursor
        else:
            if len(lote) < 100:
                break
            pagina += 1

        time.sleep(pausa)

    return resultados


def cargar_json_si_existe(ruta, valor_por_defecto):
    """Carga un archivo JSON si existe; si no, devuelve valor_por_defecto."""
    if not os.path.exists(ruta):
        return valor_por_defecto
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, type(valor_por_defecto)) else valor_por_defecto
    except (OSError, json.JSONDecodeError):
        return valor_por_defecto


def guardar_json(ruta, data):
    """Guarda un diccionario o lista en JSON con formato legible."""
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def resumir_jugador_stat(s):
    """Extrae los campos clave de un registro de /stats para no inflar de más el JSON."""
    jugador = s.get("player") or {}
    equipo = s.get("team") or {}
    return {
        "player_id": jugador.get("id"),
        "nombre": f"{jugador.get('first_name') or ''} {jugador.get('last_name') or ''}".strip(),
        "posicion": jugador.get("position"),
        "team_id": equipo.get("id"),
        "abreviatura_equipo": equipo.get("abbreviation"),
        "min": s.get("min"),
        "pts": s.get("pts"),
        "reb": s.get("reb"),
        "oreb": s.get("oreb"),
        "dreb": s.get("dreb"),
        "ast": s.get("ast"),
        "stl": s.get("stl"),
        "blk": s.get("blk"),
        "turnover": s.get("turnover"),
        "fgm": s.get("fgm"),
        "fga": s.get("fga"),
        "fg3m": s.get("fg3m"),
        "fg3a": s.get("fg3a"),
        "ftm": s.get("ftm"),
        "fta": s.get("fta"),
        "plus_minus": s.get("plus_minus"),
    }


def obtener_y_cachear_datos_partidos(game_ids_finalizados, tamano_lote=50, pausa=0.1):
    """
    Usa caché para partidos ya procesados y descarga solo los game_ids faltantes.
    Devuelve:
    - box_scores_lookup: {(game_id_int, team_id_int): {"fga": ..., "fta": ..., "oreb": ..., "tov": ...}}
    - stats_jugadores_cache: {str(game_id): [resumen_jugador, ...]}
    """
    box_scores_cache = cargar_json_si_existe(ARCHIVO_CACHE_BOX_SCORES, {})
    stats_jugadores_cache = cargar_json_si_existe(ARCHIVO_STATS_JUGADORES, {})

    faltantes = [
        gid for gid in game_ids_finalizados
        if str(gid) not in box_scores_cache
    ]

    print(
        f"Caché box scores: {len(game_ids_finalizados) - len(faltantes)} partidos listos, "
        f"{len(faltantes)} nuevos por descargar.",
        flush=True,
    )

    total_lotes = (len(faltantes) + tamano_lote - 1) // tamano_lote if faltantes else 0

    for idx, i in enumerate(range(0, len(faltantes), tamano_lote), start=1):
        lote_ids = faltantes[i : i + tamano_lote]
        print(f"Descargando /stats nuevos: lote {idx}/{total_lotes} ({len(lote_ids)} juegos)...", flush=True)
        stats_lote = pedir_con_paginacion("/stats", {"game_ids[]": lote_ids}, pausa=pausa)

        for gid in lote_ids:
            gid_str = str(gid)
            if gid_str not in box_scores_cache:
                box_scores_cache[gid_str] = {}
            if gid_str not in stats_jugadores_cache:
                stats_jugadores_cache[gid_str] = []

        for s in stats_lote:
            game_id = (s.get("game") or {}).get("id")
            team_id = (s.get("team") or {}).get("id")
            if not game_id or not team_id:
                continue

            gid_str = str(game_id)
            tid_str = str(team_id)

            box_scores_cache.setdefault(gid_str, {})
            if tid_str not in box_scores_cache[gid_str]:
                box_scores_cache[gid_str][tid_str] = {"fga": 0, "fta": 0, "oreb": 0, "tov": 0}

            box_scores_cache[gid_str][tid_str]["fga"] += s.get("fga") or 0
            box_scores_cache[gid_str][tid_str]["fta"] += s.get("fta") or 0
            box_scores_cache[gid_str][tid_str]["oreb"] += s.get("oreb") or 0
            box_scores_cache[gid_str][tid_str]["tov"] += s.get("turnover") or 0

            stats_jugadores_cache.setdefault(gid_str, []).append(resumir_jugador_stat(s))

        guardar_json(ARCHIVO_CACHE_BOX_SCORES, box_scores_cache)
        guardar_json(ARCHIVO_STATS_JUGADORES, stats_jugadores_cache)

    guardar_json(ARCHIVO_CACHE_BOX_SCORES, box_scores_cache)
    guardar_json(ARCHIVO_STATS_JUGADORES, stats_jugadores_cache)

    box_scores_lookup = {}
    for gid_str, equipos_dict in box_scores_cache.items():
        if not isinstance(equipos_dict, dict):
            continue
        for tid_str, vals in equipos_dict.items():
            try:
                box_scores_lookup[(int(gid_str), int(tid_str))] = vals
            except ValueError:
                continue

    return box_scores_lookup, stats_jugadores_cache


def estimar_posesiones_lado(fga, fta, oreb, tov, pts, opp_pts):
    """Estima posesiones de un lado ajustando el factor de tiros libres y rebotes de equipo."""
    if fga is not None and fta is not None and oreb is not None and tov is not None:
        return max(1.0, float(fga) + 0.4 * float(fta) - 1.12 * float(oreb) + float(tov))

    total_pts = float(pts) + (float(opp_pts) if opp_pts is not None else float(pts))
    return max(82.0, min(112.0, total_pts * 0.428))


def calcular_estadisticas_equipo(equipo, partidos_finalizados, box_scores):
    """Calcula métricas de temporada (incluyendo cuartos, mitades y O/U exactos) y últimos N partidos."""
    eq_id = equipo["id"]
    juegos_eq = [
        p for p in partidos_finalizados
        if (p.get("home_team") or {}).get("id") == eq_id or (p.get("visitor_team") or {}).get("id") == eq_id
    ]
    juegos_eq.sort(key=lambda x: (x.get("date") or "", x.get("id") or 0), reverse=True)

    historial_detallado = []
    pts_favor_total = 0
    pts_contra_total = 0
    pos_total = 0.0
    victorias = 0
    derrotas = 0

    cuartos_favor = {"q1": [], "q2": [], "q3": [], "q4": [], "h1": [], "h2": []}
    cuartos_contra = {"q1": [], "q2": [], "q3": [], "q4": [], "h1": [], "h2": []}
    cuartos_wins = {"q1": 0, "q2": 0, "q3": 0, "q4": 0, "h1": 0, "h2": 0}
    cuartos_total = {"q1": 0, "q2": 0, "q3": 0, "q4": 0, "h1": 0, "h2": 0}
    totales_partidos = []

    for p in juegos_eq:
        es_local = (p.get("home_team") or {}).get("id") == eq_id
        rival = p.get("visitor_team") if es_local else p.get("home_team")

        pf = p.get("home_team_score") if es_local else p.get("visitor_team_score")
        pc = p.get("visitor_team_score") if es_local else p.get("home_team_score")
        if pf is None or pc is None:
            continue

        pf = int(pf)
        pc = int(pc)
        gano = pf > pc
        if gano:
            victorias += 1
        else:
            derrotas += 1

        pts_favor_total += pf
        pts_contra_total += pc
        totales_partidos.append(pf + pc)

        rival_id = (rival or {}).get("id")
        bs_equipo = box_scores.get((p.get("id"), eq_id), {})
        bs_rival = box_scores.get((p.get("id"), rival_id), {}) if rival_id is not None else {}

        pos_eq = estimar_posesiones_lado(
            bs_equipo.get("fga"),
            bs_equipo.get("fta"),
            bs_equipo.get("oreb"),
            bs_equipo.get("tov"),
            pf,
            pc,
        )
        pos_riv = estimar_posesiones_lado(
            bs_rival.get("fga"),
            bs_rival.get("fta"),
            bs_rival.get("oreb"),
            bs_rival.get("tov"),
            pc,
            pf,
        )

        pos_est = (pos_eq + pos_riv) / 2.0
        pos_total += pos_est
        ortg_juego = round((pf / pos_est) * 100, 1)
        drtg_juego = round((pc / pos_est) * 100, 1)
        pace_juego = round(pos_est, 1)

        prefijo_propio = "home_" if es_local else "visitor_"
        prefijo_rival = "visitor_" if es_local else "home_"
        fila_cuartos = {}
        for q in ("q1", "q2", "q3", "q4"):
            val_p = p.get(f"{prefijo_propio}{q}")
            val_r = p.get(f"{prefijo_rival}{q}")
            fila_cuartos[q] = {"a_favor": val_p, "en_contra": val_r}
            if isinstance(val_p, (int, float)):
                cuartos_favor[q].append(val_p)
            if isinstance(val_r, (int, float)):
                cuartos_contra[q].append(val_r)
            if isinstance(val_p, (int, float)) and isinstance(val_r, (int, float)):
                cuartos_total[q] += 1
                if val_p > val_r:
                    cuartos_wins[q] += 1

        if all(
            isinstance(fila_cuartos[k]["a_favor"], (int, float))
            and isinstance(fila_cuartos[k]["en_contra"], (int, float))
            for k in ("q1", "q2")
        ):
            h1_p = fila_cuartos["q1"]["a_favor"] + fila_cuartos["q2"]["a_favor"]
            h1_r = fila_cuartos["q1"]["en_contra"] + fila_cuartos["q2"]["en_contra"]
            cuartos_favor["h1"].append(h1_p)
            cuartos_contra["h1"].append(h1_r)
            cuartos_total["h1"] += 1
            if h1_p > h1_r:
                cuartos_wins["h1"] += 1

        if all(
            isinstance(fila_cuartos[k]["a_favor"], (int, float))
            and isinstance(fila_cuartos[k]["en_contra"], (int, float))
            for k in ("q3", "q4")
        ):
            h2_p = fila_cuartos["q3"]["a_favor"] + fila_cuartos["q4"]["a_favor"]
            h2_r = fila_cuartos["q3"]["en_contra"] + fila_cuartos["q4"]["en_contra"]
            cuartos_favor["h2"].append(h2_p)
            cuartos_contra["h2"].append(h2_r)
            cuartos_total["h2"] += 1
            if h2_p > h2_r:
                cuartos_wins["h2"] += 1

        historial_detallado.append({
            "game_id": p.get("id"),
            "fecha": p.get("date"),
            "condicion": "local" if es_local else "visitante",
            "rival": {
                "id": (rival or {}).get("id"),
                "abreviatura": (rival or {}).get("abbreviation"),
                "nombre": (rival or {}).get("full_name"),
            },
            "resultado": "W" if gano else "L",
            "puntos_a_favor": pf,
            "puntos_en_contra": pc,
            "diferencial": pf - pc,
            "periodos": p.get("period"),
            "postseason": p.get("postseason", False),
            "cuartos": fila_cuartos,
            "avanzadas_estimadas": {
                "ortg": ortg_juego,
                "drtg": drtg_juego,
                "net_rtg": round(ortg_juego - drtg_juego, 1),
                "pace": pace_juego,
            },
            "datos_crudos_partido": p,
        })

    jugados = victorias + derrotas
    ortg_temp = round((pts_favor_total / pos_total) * 100, 1) if pos_total > 0 else 0.0
    drtg_temp = round((pts_contra_total / pos_total) * 100, 1) if pos_total > 0 else 0.0
    pace_temp = round(pos_total / jugados, 1) if jugados > 0 else 0.0

    ultimos_20 = historial_detallado[:ULTIMOS_N_PARTIDOS]
    w_l20 = sum(1 for j in ultimos_20 if j["resultado"] == "W")
    l_l20 = len(ultimos_20) - w_l20
    ortg_l20 = (
        round(sum(j["avanzadas_estimadas"]["ortg"] for j in ultimos_20) / len(ultimos_20), 1)
        if ultimos_20 else 0.0
    )
    drtg_l20 = (
        round(sum(j["avanzadas_estimadas"]["drtg"] for j in ultimos_20) / len(ultimos_20), 1)
        if ultimos_20 else 0.0
    )
    pace_l20 = (
        round(sum(j["avanzadas_estimadas"]["pace"] for j in ultimos_20) / len(ultimos_20), 1)
        if ultimos_20 else 0.0
    )

    promedios_cuartos = {}
    for q in ("q1", "q2", "q3", "q4", "h1", "h2"):
        af_lista = cuartos_favor[q]
        ec_lista = cuartos_contra[q]
        tot_q = cuartos_total[q]
        promedios_cuartos[q] = {
            "pts_favor_prom": round(sum(af_lista) / len(af_lista), 1) if af_lista else None,
            "pts_contra_prom": round(sum(ec_lista) / len(ec_lista), 1) if ec_lista else None,
            "diff_prom": round((sum(af_lista) - sum(ec_lista)) / len(af_lista), 1) if af_lista else None,
            "win_pct": round((cuartos_wins[q] / tot_q) * 100, 1) if tot_q > 0 else None,
        }

    linea_base = ((pts_favor_total + pts_contra_total) / jugados) if jugados > 0 else 0.0
    overs_szn = sum(1 for t in totales_partidos if t > linea_base)
    unders_szn = sum(1 for t in totales_partidos if t < linea_base)

    return {
        "temporada": {
            "jugados": jugados,
            "ganados": victorias,
            "perdidos": derrotas,
            "pct_victorias": round(victorias / jugados, 3) if jugados > 0 else 0.0,
            "pts_favor_prom": round(pts_favor_total / jugados, 1) if jugados > 0 else 0.0,
            "pts_contra_prom": round(pts_contra_total / jugados, 1) if jugados > 0 else 0.0,
            "margen_prom": round((pts_favor_total - pts_contra_total) / jugados, 1) if jugados > 0 else 0.0,
            "avanzadas": {
                "ortg": ortg_temp,
                "drtg": drtg_temp,
                "net_rtg": round(ortg_temp - drtg_temp, 1),
                "pace": pace_temp,
            },
            "promedios_por_cuarto": promedios_cuartos,
            "ou_season": {"overs": overs_szn, "unders": unders_szn},
        },
        "ultimos_20_resumen": {
            "partidos_incluidos": len(ultimos_20),
            "record": f"{w_l20}-{l_l20}",
            "ortg": ortg_l20,
            "drtg": drtg_l20,
            "net_rtg": round(ortg_l20 - drtg_l20, 1),
            "pace": pace_l20,
        },
        "ultimos_20_partidos": ultimos_20,
    }


def main():
    equipos = pedir_con_paginacion("/teams", {})
    partidos = pedir_con_paginacion("/games", {"seasons[]": [TEMPORADA]})

    finalizados = [
        p for p in partidos
        if str(p.get("status", "")).lower() == "final"
        and not p.get("postseason", False)
        and p.get("id") not in JUEGOS_EXCLUIDOS_RECORD
        and p.get("home_team_score") is not None
        and p.get("visitor_team_score") is not None
    ]

    ids_finalizados = [p["id"] for p in finalizados if p.get("id") is not None]
    box_scores_lookup, stats_jugadores_cache = obtener_y_cachear_datos_partidos(ids_finalizados)

    resumen_equipos = []
    for eq in equipos:
        conf = eq.get("conference")
        if conf not in ("East", "West"):
            continue

        stats = calcular_estadisticas_equipo(eq, finalizados, box_scores_lookup)
        if stats["temporada"]["jugados"] == 0:
            continue

        resumen_equipos.append({
            "id": eq.get("id"),
            "abreviatura": eq.get("abbreviation"),
            "nombre": eq.get("full_name"),
            "ciudad": eq.get("city"),
            "conferencia": conf,
            "division": eq.get("division"),
            **stats,
        })

    resumen_equipos.sort(key=lambda x: x["temporada"]["avanzadas"]["net_rtg"], reverse=True)

    salida = {
        "actualizado_en": datetime.now().isoformat(),
        "temporada": TEMPORADA,
        "total_equipos": len(resumen_equipos),
        "total_partidos_temporada_cargados": len(partidos),
        "total_partidos_finalizados_usados": len(finalizados),
        "total_partidos_con_stats_jugadores": len(stats_jugadores_cache),
        "nota_metricas": (
            "ORtg, DRtg, NetRtg y Pace calculados con datos de box score (/stats) "
            "de la temporada para los 30 equipos, usando caché incremental."
        ),
        "equipos": resumen_equipos,
    }

    guardar_json("datos.json", salida)

    print(
        f"Listo: {len(resumen_equipos)} equipos y {len(finalizados)} partidos finalizados "
        f"procesados en datos.json"
    )


if __name__ == "__main__":
    main()
