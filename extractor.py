import os
import requests
import gspread
import json
from datetime import datetime

META_TOKEN = os.environ.get('META_TOKEN')
GOOGLE_CREDS_JSON = os.environ.get('GOOGLE_CREDENTIALS')

CLIENTES = {
    "Naty Torrente": {"ig_id": "17841413473849283", "fb_id": "1520359784483889", "sheet": "Naty Torrente"},
    "Espacio Macala": {"ig_id": "17841477438562593", "fb_id": "957947710741211", "sheet": "Espacio Macala"},
    "Empreadictos": {"ig_id": "17841400527891627", "fb_id": "653238674533202", "sheet": "Empreadictos"}
}

def obtener_todas_las_paginas(url_inicial):
    """Recorre todas las páginas de resultados de Meta sin límite de publicaciones."""
    todos_los_posts = []
    url_actual = url_inicial
    while url_actual:
        try:
            respuesta = requests.get(url_actual).json()
            if 'data' in respuesta:
                todos_los_posts.extend(respuesta['data'])
            else:
                if 'error' in respuesta:
                    print(f"⚠️ Aviso de API Meta: {respuesta['error'].get('message')}")
                break
            url_actual = respuesta.get('paging', {}).get('next')
        except Exception as e:
            print(f"❌ Error paginando resultados: {str(e)}")
            break
    return todos_los_posts

def procesar_clientes():
    fecha_hoy = datetime.now().strftime("%Y-%m-%d")
    print("Conectando con Google Sheets para memoria histórica completa...")
    try:
        credenciales_dict = json.loads(GOOGLE_CREDS_JSON)
        gc = gspread.service_account_from_dict(credenciales_dict)
        doc = gc.open("Resultados clientes EMPREADICTOS")
    except Exception as e:
        print(f"❌ Error crítico conectando a Google Sheets: {str(e)}")
        return

    for cliente, datos in CLIENTES.items():
        ig_id = datos["ig_id"]
        fb_id = datos["fb_id"]
        nombre_pestana = datos["sheet"]
        print(f"\n--- Analizando TODO el historial de {cliente} ---")
        
        try:
            hoja = doc.worksheet(nombre_pestana)
        except gspread.exceptions.WorksheetNotFound:
            print(f"⚠️ No se encontró la pestaña '{nombre_pestana}'")
            continue

        registros = hoja.get_all_values()
        historial_links = {}
        
        if len(registros) == 0:
            hoja.append_row([
                "Fecha de Consulta", "Red Social", "Seguidores Totales", 
                "Fecha del Post", "Tipo / Mensaje", "Likes Totales", 
                "Comentarios Totales", "Visualizaciones (Views)", 
                "Interacción Hoy (Incremento)", "Link del Post"
            ])
        else:
            for fila in registros[1:]:
                if len(fila) >= 10:
                    link = fila[9].strip()
                    try:
                        likes_reg = int(fila[5])
                        comentarios_reg = int(fila[6])
                        # Conserva siempre el registro más alto guardado para ese enlace
                        if link not in historial_links:
                            historial_links[link] = {'likes': likes_reg, 'comentarios': comentarios_reg}
                        else:
                            if likes_reg > historial_links[link]['likes']:
                                historial_links[link]['likes'] = likes_reg
                            if comentarios_reg > historial_links[link]['comentarios']:
                                historial_links[link]['comentarios'] = comentarios_reg
                    except ValueError:
                        pass

        filas_a_guardar = []
        seguidores_ig, seguidores_fb = 0, 0
        try:
            res_ig_basic = requests.get(f"https://graph.facebook.com/v22.0/{ig_id}?fields=followers_count&access_token={META_TOKEN}").json()
            seguidores_ig = res_ig_basic.get('followers_count', 0)
            res_fb_basic = requests.get(f"https://graph.facebook.com/v22.0/{fb_id}?fields=followers_count&access_token={META_TOKEN}").json()
            seguidores_fb = res_fb_basic.get('followers_count', 0)
        except Exception as e:
            print(f"⚠️ Error obteniendo seguidores: {str(e)}")

        # 3. ANALIZAR INSTAGRAM (SIN LÍMITE DE PUBLICACIONES)
        url_ig = f"https://graph.facebook.com/v22.0/{ig_id}/media?fields=id,media_type,like_count,comments_count,permalink,timestamp&limit=50&access_token={META_TOKEN}"
        posts_ig = obtener_todas_las_paginas(url_ig)
        print(f"📸 Instagram: {len(posts_ig)} publicaciones totales revisadas.")

        for post in posts_ig:
            post_id = post.get('id')
            link = post.get('permalink', 'N/A').strip()
            likes_actuales = int(post.get('like_count', 0))
            comentarios_actuales = int(post.get('comments_count', 0))
            fecha_post = post.get('timestamp', '')[:10]
            tipo = post.get('media_type', 'N/A')
            
            es_nuevo_en_sheet = (link not in historial_links)
            es_publicado_hoy = (fecha_post == fecha_hoy)
            
            diff_likes = 0
            diff_comentarios = 0
            if not es_nuevo_en_sheet:
                diff_likes = likes_actuales - historial_links[link]['likes']
                diff_comentarios = comentarios_actuales - historial_links[link]['comentarios']

            guardar = False
            incremento = ""

            if es_publicado_hoy and es_nuevo_en_sheet:
                incremento = "🌟 PUBLICACIÓN NUEVA"
                guardar = True
            elif es_nuevo_en_sheet:
                incremento = "Registro Base Histórico"
                guardar = True
            elif diff_likes > 0 or diff_comentarios > 0:
                incremento = f"📈 INCREMENTO: +{max(0, diff_likes)} Likes, +{max(0, diff_comentarios)} Comentarios"
                guardar = True

            # Solo consulta insights de visualizaciones si la fila se va a guardar (ahorra peticiones a la API)
            if guardar:
                views = 0
                try:
                    if tipo == 'VIDEO':
                        url_views = f"https://graph.facebook.com/v22.0/{post_id}/insights?metric=views&access_token={META_TOKEN}"
                    else:
                        url_views = f"https://graph.facebook.com/v22.0/{post_id}/insights?metric=reach&access_token={META_TOKEN}"
                    res_views = requests.get(url_views).json()
                    if 'data' in res_views and len(res_views['data']) > 0:
                        views = res_views['data'][0]['values'][0]['value']
                except Exception:
                    pass

                filas_a_guardar.append([
                    fecha_hoy, "Instagram", seguidores_ig, fecha_post, tipo, 
                    likes_actuales, comentarios_actuales, views, incremento, link
                ])

        # 4. ANALIZAR FACEBOOK (SIN LÍMITE DE PUBLICACIONES)
        url_fb = f"https://graph.facebook.com/v22.0/{fb_id}/posts?fields=id,message,permalink_url,likes.summary(true),comments.summary(true),created_time&limit=50&access_token={META_TOKEN}"
        posts_fb = obtener_todas_las_paginas(url_fb)
        print(f"📘 Facebook: {len(posts_fb)} publicaciones totales revisadas.")

        for post in posts_fb:
            post_id = post.get('id')
            link = post.get('permalink_url', 'N/A').strip()
            likes_actuales = int(post.get('likes', {}).get('summary', {}).get('total_count', 0))
            comentarios_actuales = int(post.get('comments', {}).get('summary', {}).get('total_count', 0))
            fecha_post = post.get('created_time', '')[:10]
            mensaje = (post.get('message') or 'Sin texto')[:30] + "..."

            es_nuevo_en_sheet = (link not in historial_links)
            es_publicado_hoy = (fecha_post == fecha_hoy)

            diff_likes = 0
            diff_comentarios = 0
            if not es_nuevo_en_sheet:
                diff_likes = likes_actuales - historial_links[link]['likes']
                diff_comentarios = comentarios_actuales - historial_links[link]['comentarios']

            guardar = False
            incremento = ""

            if es_publicado_hoy and es_nuevo_en_sheet:
                incremento = "🌟 PUBLICACIÓN NUEVA"
                guardar = True
            elif es_nuevo_en_sheet:
                incremento = "Registro Base Histórico"
                guardar = True
            elif diff_likes > 0 or diff_comentarios > 0:
                incremento = f"📈 INCREMENTO: +{max(0, diff_likes)} Likes, +{max(0, diff_comentarios)} Comentarios"
                guardar = True

            if guardar:
                views = 0
                try:
                    url_views_fb = f"https://graph.facebook.com/v22.0/{post_id}/insights/post_impressions?access_token={META_TOKEN}"
                    res_views_fb = requests.get(url_views_fb).json()
                    if 'data' in res_views_fb and len(res_views_fb['data']) > 0:
                        views = res_views_fb['data'][0]['values'][0]['value']
                except Exception:
                    pass

                filas_a_guardar.append([
                    fecha_hoy, "Facebook", seguidores_fb, fecha_post, mensaje, 
                    likes_actuales, comentarios_actuales, views, incremento, link
                ])

        # 5. GUARDAR EN GOOGLE SHEETS EN BLOQUE
        if filas_a_guardar:
            try:
                hoja.append_rows(filas_a_guardar)
                print(f"✅ Se guardaron {len(filas_a_guardar)} movimientos hoy en '{nombre_pestana}'")
            except Exception as e:
                print(f"❌ Error guardando filas en Google Sheets: {str(e)}")
        else:
            print(f"😴 No hubo publicaciones nuevas ni incrementos en todo el historial de {cliente}")

if __name__ == "__main__":
    procesar_clientes()
    print("Flujo 100% completado.")
