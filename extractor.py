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

# IDs verificados por cliente
CLIENTES = [
    {
        "nombre": "Naty Torrente",
        "ig_id": "17841400527891627",
        "fb_id": "957947710741211",
    },
    {
        "nombre": "Espacio Macala",
        "ig_id": "17841477438562593",
        "fb_id": "1520359784483889",
    },
    {
        "nombre": "Empreadictos",
        "ig_id": "17841413473849283",
        "fb_id": "653238674533202",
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


def obtener_page_token(fb_id, user_token):
    """Obtiene el Page Access Token específico de cada página desde el User/System Token."""
    url = f"https://graph.facebook.com/{API_VERSION}/{fb_id}"
    params = {"fields": "access_token", "access_token": user_token}
    try:
        resp = requests.get(url, params=params, timeout=30).json()
        if "access_token" in resp:
            return resp["access_token"]
        if "error" in resp:
            print(f"⚠️ Aviso obteniendo Page Token ({fb_id}): {resp['error'].get('message')}")
    except Exception as e:
        print(f"⚠️ Error de red obteniendo Page Token ({fb_id}): {e}")
    return user_token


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


def obtener_seguidores_ig(ig_id, token):
    url = f"https://graph.facebook.com/{API_VERSION}/{ig_id}"
    params = {"fields": "followers_count", "access_token": token}
    resp = requests.get(url, params=params, timeout=30).json()
    return resp.get("followers_count", 0)


def obtener_seguidores_fb(fb_id, page_token):
    url = f"https://graph.facebook.com/{API_VERSION}/{fb_id}"
    params = {"fields": "followers_count,fan_count", "access_token": page_token}
    resp = requests.get(url, params=params, timeout=30).json()
    return resp.get("followers_count") or resp.get("fan_count") or 0


def obtener_vistas_ig(media_id, media_type, token):
    url = f"https://graph.facebook.com/{API_VERSION}/{media_id}/insights"
    metricas = "views,reach" if media_type in ("VIDEO", "REELS") else "reach"
    params = {"metric": metricas, "access_token": token}
    resp = requests.get(url, params=params, timeout=30).json()
    for item in resp.get("data", []):
        valores = item.get("values", [])
        if valores:
            return valores[0].get("value", 0)
    return 0


def cargar_memoria_historica(sheet):
    """
    Lee el historial existente respetando el orden exacto A:J de la hoja:
    A (0): Fecha
    B (1): Red social
    C (2): seguidores
    D (3): Fecha de publicación
    E (4): Formato
    F (5): likes
    G (6): comentarios
    H (7): visualizaciones
    I (8): Estado / Novedad
    J (9): Link publicación
    """
    registros = sheet.get_all_values()
    memoria = {}
    if len(registros) <= 1:
        return memoria

    for fila in registros[1:]:
        if len(fila) < 8:
            continue
        red = fila[1].strip()
        link = fila[9].strip() if len(fila) > 9 else ""
        clave = link or f"{fila[3].strip()}_{fila[4].strip()}"
        if not clave or clave == "_":
            continue
        try:
            likes = int(float(fila[5] or 0))
            comentarios = int(float(fila[6] or 0))
            vistas = int(float(fila[7] or 0))
        except ValueError:
            likes, comentarios, vistas = 0, 0, 0

        memoria[(red, clave)] = {
            "likes": likes,
            "comentarios": comentarios,
            "vistas": vistas,
        }
    return memoria


def procesar_cliente(spreadsheet, cliente, fecha_hoy):
    nombre = cliente["nombre"]
    ig_id = cliente["ig_id"]
    fb_id = cliente["fb_id"]

    print(f"\n--- Analizando TODO el historial de {nombre} ---")
    sheet = spreadsheet.worksheet(nombre)
    memoria = cargar_memoria_historica(sheet)
    nuevas_filas = []

    # 1. INSTAGRAM
    seguidores_ig = obtener_seguidores_ig(ig_id, META_TOKEN)
    url_ig = f"https://graph.facebook.com/{API_VERSION}/{ig_id}/media"
    params_ig = {
        "fields": "id,media_type,timestamp,like_count,comments_count,permalink",
        "limit": 100,
        "access_token": META_TOKEN,
    }
    posts_ig = obtener_todas_las_paginas(url_ig, params_ig)
    print(f"📸 Instagram: {len(posts_ig)} publicaciones totales revisadas.")

    for post in posts_ig:
        fecha_post = post.get("timestamp", "")[:10]
        tipo = post.get("media_type", "POST")
        likes = int(post.get("like_count", 0))
        comentarios = int(post.get("comments_count", 0))
        vistas = obtener_vistas_ig(post.get("id", ""), tipo, META_TOKEN)
        link = post.get("permalink", "")
        clave = link or f"{fecha_post}_{tipo}"

        previo = memoria.get(("Instagram", clave))
        if previo is None:
            estado = "🌟 PUBLICACIÓN NUEVA" if fecha_post == fecha_hoy else "Registro Base Histórico"
        elif (
            likes != previo["likes"]
            or comentarios != previo["comentarios"]
            or vistas != previo["vistas"]
        ):
            d_likes = likes - previo["likes"]
            d_com = comentarios - previo["comentarios"]
            estado = f"📈 INCREMENTO: +{d_likes} Likes, +{d_com} Comentarios"
        else:
            continue

        # Orden exacto A:J:
        # [Fecha, Red social, seguidores, Fecha de publicación, Formato, likes, comentarios, visualizaciones, Estado, Link publicación]
        nuevas_filas.append([
            fecha_hoy,
            "Instagram",
            seguidores_ig,
            fecha_post,
            tipo,
            likes,
            comentarios,
            vistas,
            estado,
            link,
        ])

    # 2. FACEBOOK (con Page Access Token dinámico)
    page_token = obtener_page_token(fb_id, META_TOKEN)
    seguidores_fb = obtener_seguidores_fb(fb_id, page_token)
    url_fb = f"https://graph.facebook.com/{API_VERSION}/{fb_id}/posts"
    params_fb = {
        "fields": "id,created_time,permalink_url,likes.summary(true),comments.summary(true)",
        "limit": 100,
        "access_token": page_token,
    }
    posts_fb = obtener_todas_las_paginas(url_fb, params_fb)
    print(f"📘 Facebook: {len(posts_fb)} publicaciones totales revisadas.")

    for post in posts_fb:
        fecha_post = post.get("created_time", "")[:10]
        tipo = "POST"
        likes = int(post.get("likes", {}).get("summary", {}).get("total_count", 0))
        comentarios = int(post.get("comments", {}).get("summary", {}).get("total_count", 0))
        vistas = 0
        link = post.get("permalink_url", "")
        clave = link or f"{fecha_post}_{post.get('id', '')}"

        previo = memoria.get(("Facebook", clave))
        if previo is None:
            estado = "🌟 PUBLICACIÓN NUEVA" if fecha_post == fecha_hoy else "Registro Base Histórico"
        elif likes != previo["likes"] or comentarios != previo["comentarios"]:
            d_likes = likes - previo["likes"]
            d_com = comentarios - previo["comentarios"]
            estado = f"📈 INCREMENTO: +{d_likes} Likes, +{d_com} Comentarios"
        else:
            continue

        nuevas_filas.append([
            fecha_hoy,
            "Facebook",
            seguidores_fb,
            fecha_post,
            tipo,
            likes,
            comentarios,
            vistas,
            estado,
            link,
        ])

    # 3. GUARDADO EN GOOGLE SHEETS
    if nuevas_filas:
        sheet.append_rows(nuevas_filas, value_input_option="USER_ENTERED")
        print(f"✅ Se guardaron {len(nuevas_filas)} movimientos hoy en '{nombre}'")
    else:
        print(f"😴 No hubo publicaciones nuevas ni incrementos en todo el historial de {nombre}")


def main():
    print("Conectando con Google Sheets para memoria histórica completa...")
    spreadsheet = conectar_sheets()
    zona_bogota = timezone(timedelta(hours=-5))
    fecha_hoy = datetime.now(zona_bogota).strftime("%Y-%m-%d")

    for cliente in CLIENTES:
        procesar_cliente(spreadsheet, cliente, fecha_hoy)

    print("Flujo 100% completado.")


if __name__ == "__main__":
    main()
