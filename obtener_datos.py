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

HEADERS = {"Authorization": API_KEY}


def pedir_con_paginacion(endpoint, params_base, pausa=0.25):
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


def obtener_box_scores_por_juegos(game_ids, tamano_lote=25, pausa=0.1):
    """Descarga /stats por lotes de game_ids y suma FGA, FTA, OREB y TOV."""
    por_juego_equipo = {}
    total_lotes = (len(game_ids) + tamano_lote - 1) // tamano_lote

    for idx, i in enumerate(range(0, len(game_ids), tamano_lote), start=1):
        lote_ids = game_ids[i : i + tamano_lote]
        print(f"Descargando box scores: lote {idx}/{total_lotes}...", flush=True)
        stats_lote = pedir_con_paginacion("/stats", {"game_ids[]": lote_ids}, pausa=pausa)

        for s in stats_lote:
            game_id = (s.get("game") or {}).get("id")
            team_id = (s.get("team") or {}).get("id")
            if not game_id or not team_id:
                continue

            clave = (game_id, team_id)
            if clave not in por_juego_equipo:
                por_juego_equipo[clave] = {"fga": 0, "fta": 0, "oreb": 0, "tov": 0}

            por_juego_equipo[clave]["fga"] += s.get("fga") or 0
            por_juego_equipo[clave]["fta"] += s.get("fta") or 0
            por_juego_equipo[clave]["oreb"] += s.get("oreb") or 0
            por_juego_equipo[clave]["tov"] += s.get("turnover") or 0

    return por_juego_equipo


def estimar_posesiones(pts, opp_pts=None, fga=None, fta=None, oreb=None, tov=None):
    """Estima posesiones con fórmula de box score o respaldo por marcador si falta alguno."""
    if fga is not None and fta is not None and oreb is not None and tov is not None:
        return max(1.0, float(fga) + 0.44 * float(fta) - float(oreb) + float(tov))

    total_pts = float(pts) + (float(opp_pts) if opp_pts is not None else float(pts))
    return max(82.0, min(112.0, total_pts * 0.442))


def calcular_estadisticas_equipo(equipo, partidos_finalizados, box_scores):
    """Calcula métricas de temporada y últimos N partidos para un equipo."""
    eq_id = equipo["id"]
    juegos_eq = [
        p for p in partidos_finalizados
        if (p.get("home_team") or {}).get("id") == eq_id or (p.get("visitor_team") or {}).get("id") == eq_id
    ]
    # Ordenar de más reciente a más antiguo por fecha/id
    juegos_eq.sort(key=lambda x: (x.get("date") or "", x.get("id") or 0), reverse=True)

    historial_detallado = []
    pts_favor_total = 0
    pts_contra_total = 0
    pos_total = 0.0
    victorias = 0
    derrotas = 0
    cuartos_favor = {"q1": [], "q2": [], "q3": [], "q4": []}
    cuartos_contra = {"q1": [], "q2": [], "q3": [], "q4": []}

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

        bs_equipo = box_scores.get((p.get("id"), eq_id), {})
        pos_est = estimar_posesiones(
            pf,
            opp_pts=pc,
            fga=bs_equipo.get("fga"),
            fta=bs_equipo.get("fta"),
            oreb=bs_equipo.get("oreb"),
            tov=bs_equipo.get("tov"),
        )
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
    for q in ("q1", "q2", "q3", "q4"):
        af_lista = cuartos_favor[q]
        ec_lista = cuartos_contra[q]
        promedios_cuartos[q] = {
            "pts_favor_prom": round(sum(af_lista) / len(af_lista), 1) if af_lista else None,
            "pts_contra_prom": round(sum(ec_lista) / len(ec_lista), 1) if ec_lista else None,
        }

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
        ids_finalizados = [p["id"] for p in finalizados if p.get("id") is not None]
    box_scores = obtener_box_scores_por_juegos(ids_finalizados)
    ]

    resumen_equipos = []
    for eq in equipos:
        conf = eq.get("conference")
        if conf not in ("East", "West"):
            continue

        stats = calcular_estadisticas_equipo(eq, finalizados, box_scores)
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
        "nota_metricas": (
            "ORtg, DRtg, NetRtg y Pace calculados con datos de box score (/stats) "
            "de la temporada para los 30 equipos."
        ),
        "equipos": resumen_equipos,
    }

    with open("datos.json", "w", encoding="utf-8") as archivo:
        json.dump(salida, archivo, indent=2, ensure_ascii=False)

    print(
        f"Listo: {len(resumen_equipos)} equipos y {len(finalizados)} partidos finalizados "
        f"procesados en datos.json"
    )


if __name__ == "__main__":
    main()
