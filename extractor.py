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
        "ig_id": "17841413473849283",
        "ig_username_esperado": "natytorrente",
        "fb_id": "1520359784483889",
        "fb_name_esperado": "natytorrente",
    },
    {
        "nombre": "Espacio Macala",
        "ig_id": "17841477438562593",
        "ig_username_esperado": "espacio_macala",
        "fb_id": "957947710741211",
        "fb_name_esperado": "espaciomacala",
    },
    {
        "nombre": "Empreadictos",
        "ig_id": "17841400527891627",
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
    seguidores = resp.get("followers_count") or resp.get("fan_count") or 0
    return nombre, int(seguidores)


def obtener_vistas_ig(media_id, media_type, token):
    url = f"https://graph.facebook.com/{API_VERSION}/{media_id}/insights"
    metricas = "views,reach" if media_type in ("VIDEO", "REELS") else "reach"
    params = {"metric": metricas, "access_token": token}
    resp = requests.get(url, params=params, timeout=30).json()
    for item in resp.get("data", []):
        valores = item.get("values", [])
        if valores:
            return int(valores[0].get("value", 0))
    return 0


def cargar_memoria_historica(sheet):
    """
    Lee el último estado registrado por cada publicación respetando A:J:
    A (0): Fecha | B (1): Red social | C (2): seguidores | D (3): Fecha de publicación
    E (4): Formato | F (5): likes | G (6): comentarios | H (7): visualizaciones
    I (8): Estado | J (9): Link publicación
    """
    registros = sheet.get_all_values()
    memoria = {}
    if len(registros) <= 1:
        return memoria

    for fila in registros[1:]:
        if len(fila) < 8:
            continue
        red = fila[1].strip()
        link_norm = normalizar_link(fila[9]) if len(fila) > 9 else ""
        clave = link_norm or f"{fila[3].strip()}_{fila[4].strip()}"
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


def formatear_incremento(likes, comentarios, vistas, previo):
    cambios = []
    d_likes = likes - previo["likes"]
    d_com = comentarios - previo["comentarios"]
    d_vistas = vistas - previo["vistas"]
    if d_likes != 0:
        cambios.append(f"{d_likes:+d} Likes")
    if d_com != 0:
        cambios.append(f"{d_com:+d} Comentarios")
    if d_vistas != 0:
        cambios.append(f"{d_vistas:+d} Vistas")
    return f"📈 INCREMENTO: {', '.join(cambios)}"


def procesar_cliente(spreadsheet, cliente, fecha_hoy, mapa_page_tokens):
    nombre = cliente["nombre"]
    ig_id = cliente["ig_id"]
    fb_id = cliente["fb_id"]

    print(f"\n--- Analizando TODO el historial de {nombre} ---")

    # Candado 1: Validar identidad de Instagram antes de tocar la pestaña
    ig_username, seguidores_ig = obtener_info_ig(ig_id, META_TOKEN)
    if cliente["ig_username_esperado"] not in ig_username:
        raise ValueError(
            f"🚨 BLOQUEO DE SEGURIDAD en '{nombre}': el ig_id {ig_id} pertenece a '@{ig_username}', "
            f"no a '{cliente['ig_username_esperado']}'. Se aborta escritura."
        )

    sheet = spreadsheet.worksheet(nombre)
    memoria = cargar_memoria_historica(sheet)
    nuevas_filas = []

    # 1. INSTAGRAM
    url_ig = f"https://graph.facebook.com/{API_VERSION}/{ig_id}/media"
    params_ig = {
        "fields": "id,media_type,timestamp,like_count,comments_count,permalink",
        "limit": 100,
        "access_token": META_TOKEN,
    }
    posts_ig = obtener_todas_las_paginas(url_ig, params_ig)
    print(f"📸 Instagram (@{ig_username} | {seguidores_ig} seg): {len(posts_ig)} publicaciones revisadas.")

    for post in posts_ig:
        fecha_post = post.get("timestamp", "")[:10]
        tipo = post.get("media_type", "POST")
        likes = int(post.get("like_count", 0))
        comentarios = int(post.get("comments_count", 0))
        vistas = obtener_vistas_ig(post.get("id", ""), tipo, META_TOKEN)
        link_raw = post.get("permalink", "")
        link_norm = normalizar_link(link_raw)
        clave = link_norm or f"{fecha_post}_{tipo}"

        previo = memoria.get(("Instagram", clave))
        if previo is None:
            estado = "🌟 PUBLICACIÓN NUEVA" if fecha_post == fecha_hoy else "Registro Base Histórico"
        elif (
            likes != previo["likes"]
            or comentarios != previo["comentarios"]
            or vistas != previo["vistas"]
        ):
            estado = formatear_incremento(likes, comentarios, vistas, previo)
        else:
            continue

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
            link_norm or link_raw,
        ])

    # 2. FACEBOOK
    info_pagina = mapa_page_tokens.get(str(fb_id).strip(), {})
    page_token = info_pagina.get("token", META_TOKEN)
    fb_name, seguidores_fb = obtener_info_fb(fb_id, page_token)

    # Candado 2: Validar identidad de Facebook antes de leer posts
    if fb_name and cliente["fb_name_esperado"] not in fb_name:
        raise ValueError(
            f"🚨 BLOQUEO DE SEGURIDAD en '{nombre}': el fb_id {fb_id} pertenece a '{fb_name}', "
            f"no a '{cliente['fb_name_esperado']}'. Se aborta escritura."
        )

    url_fb = f"https://graph.facebook.com/{API_VERSION}/{fb_id}/posts"
    params_fb = {
        "fields": "id,created_time,permalink_url,likes.summary(true),comments.summary(true)",
        "limit": 100,
        "access_token": page_token,
    }
    posts_fb = obtener_todas_las_paginas(url_fb, params_fb)
    print(f"📘 Facebook ({fb_name or fb_id} | {seguidores_fb} seg): {len(posts_fb)} publicaciones revisadas.")

    for post in posts_fb:
        fecha_post = post.get("created_time", "")[:10]
        tipo = "POST"
        likes = int(post.get("likes", {}).get("summary", {}).get("total_count", 0))
        comentarios = int(post.get("comments", {}).get("summary", {}).get("total_count", 0))
        vistas = 0
        link_raw = post.get("permalink_url", "")
        link_norm = normalizar_link(link_raw)
        clave = link_norm or f"{fecha_post}_{post.get('id', '')}"

        previo = memoria.get(("Facebook", clave))
        if previo is None:
            estado = "🌟 PUBLICACIÓN NUEVA" if fecha_post == fecha_hoy else "Registro Base Histórico"
        elif likes != previo["likes"] or comentarios != previo["comentarios"]:
            estado = formatear_incremento(likes, comentarios, vistas, previo)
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
            link_norm or link_raw,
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
    mapa_page_tokens = obtener_mapa_page_tokens(META_TOKEN)
    print("Páginas detectadas en me/accounts:", list(mapa_page_tokens.keys()))

    for cliente in CLIENTES:
        procesar_cliente(spreadsheet, cliente, fecha_hoy, mapa_page_tokens)

    print("Flujo 100% completado.")


if __name__ == "__main__":
    main()
