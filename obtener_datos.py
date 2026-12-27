import json
import os
from datetime import datetime
import requests

API_KEY = os.environ.get("BALLDONTLIE_API_KEY", "TU_API_KEY_AQUI")
URL = "https://api.balldontlie.io/v1/games"

headers = {
    "Authorization": API_KEY
}

params = {
    "per_page": 10,
    "seasons[]": [2026]
}

respuesta = requests.get(URL, headers=headers, params=params, timeout=15)

if respuesta.status_code == 200:
    datos_api = respuesta.json()
    salida = {
        "actualizado_en": datetime.now().isoformat(),
        "total_partidos": len(datos_api.get("data", [])),
        "partidos": datos_api.get("data", [])
    }

    with open("datos.json", "w", encoding="utf-8") as archivo:
        json.dump(salida, archivo, indent=2, ensure_ascii=False)

    print(f"Listo: se guardaron {salida['total_partidos']} partidos en datos.json")
else:
    print(f"Error al consultar la API. Código: {respuesta.status_code}")
    print(respuesta.text)
