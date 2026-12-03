import os
import json
from datetime import datetime, timezone, timedelta
import requests
import gspread
from google.oauth2.service_account import Credentials

# --- CONFIGURACIÓN ---
META_TOKEN = os.environ.get("META_TOKEN")
GOOGLE_CREDS_JSON = os.environ.get("GOOGLE_CREDENTIALS")
SHEET_NAME = "Resultados clientes EMPREADICTOS"
API_VERSION = "v22.0"

# Configuración blindada: valida username de IG y nombre de FB antes de escribir
CLIENTES = [
    {
        "nombre": "Naty Torrente",
        "ig_id": "17841400527891627",
        "ig_username_esperado": "natytorrente",
        "fb_id": "1520359784483889",
        "fb_name_esperado": "natytorrente",
    },
    {
        "nombre": "Espacio Macala",
        "ig_id": "17841477438562593",
        "ig_username_esperado": "espaciomacala",
        "fb_id": "957947710741211",
        "fb_name_esperado": "espaciomacala",
    },
    {
        "nombre": "Empreadictos",
        "ig_id": "17841413473849283",
        "ig_username_esperado": "empreadictos",
        "fb_id": "653238674533202",
        "fb_name_esperado": "empreadictos",
    },
]


def conectar_sheets():
    creds_dict = json.loads(GOOGLE_CREDS_JSON)
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    creds = Credentials.from_service_account_info(creds_dict, scopes=scopes)
    client = gspread.authorize(creds)
    return client.open(SHEET_NAME)


def normalizar_link(url):
    """Elimina parámetros de rastreo (?igsh=...) y barras finales para evitar falsos duplicados."""
    if not url:
        return ""
    return url.split("?")[0].rstrip("/").strip()


def obtener_mapa_page_tokens(user_token):
    """Obtiene {fb_id: {'token': page_access_token, 'name': page_name}} desde me/accounts."""
    url = f"https://graph.facebook.com/{API_VERSION}/me/accounts"
    params = {"fields": "id,name,access_token", "limit": 100, "access_token": user_token}
    mapa = {}
    try:
        paginas = obtener_todas_las_paginas(url, params)
        for p in paginas:
            fb_id = str(p.get("id", "")).strip()
            ptoken = p.get("access_token")
            pname = (p.get("name") or "").strip()
            if fb_id and ptoken:
                mapa[fb_id] = {"token": ptoken, "name": pname}
    except Exception as e:
        print(f"⚠️ Error obteniendo Page Tokens desde me/accounts: {e}")
    return mapa


def obtener_todas_las_paginas(url, params):
    """Recorre todas las páginas de la API de Meta sin límite de publicaciones."""
    resultados = []
    next_url = url
    next_params = params.copy()

    while next_url:
        resp = requests.get(next_url, params=next_params, timeout=30).json()
        if "error" in resp:
            print(f"⚠️ Aviso de API Meta: {resp['error'].get('message')}")
            break
        resultados.extend(resp.get("data", []))
        next_url = resp.get("paging", {}).get("next")
        next_params = {}
    return resultados


def obtener_info_ig(ig_id, token):
    """Devuelve (username, followers_count) para validar identidad antes de escribir."""
    url = f"https://graph.facebook.com/{API_VERSION}/{ig_id}"
    params = {"fields": "username,followers_count", "access_token": token}
    resp = requests.get(url, params=params, timeout=30).json()
    if "error" in resp:
        raise RuntimeError(f"Error API IG ({ig_id}): {resp['error'].get('message')}")
    username = (resp.get("username") or "").lower().replace(" ", "").strip()
    return username, int(resp.get("followers_count", 0))


def obtener_info_fb(fb_id, page_token):
    """Devuelve (name, followers_count) para validar identidad antes de escribir."""
    url = f"https://graph.facebook.com/{API_VERSION}/{fb_id}"
    params = {"fields": "name,followers_count,fan_count", "access_token": page_token}
    resp = requests.get(url, params=params, timeout=30).json()
    if "error" in resp:
        print(f"⚠️ Aviso API FB ({fb_id}): {resp['error'].get('message')}")
        return "", 0
    nombre = (resp.get("name") or "").lower().replace(" ", "").strip()
    seguidores = resp.get("followers_count") or resp.get("fan_
