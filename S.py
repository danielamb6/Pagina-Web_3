from flask import Flask, jsonify, request, send_file, send_from_directory
from flask_cors import CORS
import psycopg2
from psycopg2.extras import RealDictCursor
from datetime import datetime
import cloudinary
import cloudinary.uploader
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak, Image
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.graphics.shapes import Drawing
from reportlab.graphics.charts.piecharts import Pie
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.linecharts import HorizontalLineChart
from reportlab.pdfgen import canvas as pdf_canvas
from io import BytesIO
import bcrypt
import os
import functools

# ─── MEMBRETE INSITRA ────────────────────────────────────────────────────────
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_LOGO_PATH = os.path.join(_BASE_DIR, 'insitra_logo.png')
_BG_PATH   = os.path.join(_BASE_DIR, 'insitra_bg.jpeg')

# Colores corporativos INSITRA
COLOR_AZUL_MARINO = colors.HexColor('#1B2B4B')   # barra superior
COLOR_VINO        = colors.HexColor('#8B1A4A')   # línea inferior / acento
COLOR_AZUL_TABLA  = colors.HexColor('#1e3a5f')   # encabezados de tabla

def _membrete_callback(c: pdf_canvas.Canvas, doc):
    c.saveState()
    W, H = c._pagesize

    # 1. Fondo patrón (marca de agua) — toda la página, muy transparente
    if os.path.exists(_BG_PATH):
        c.setFillAlpha(0.08)
        c.drawImage(_BG_PATH, 0, 0, width=W, height=H, preserveAspectRatio=False, mask='auto')
        c.setFillAlpha(1.0)

    # 2. Barra azul marino superior derecha
    barra_w = W * 0.72
    barra_h = 18
    c.setFillColor(COLOR_AZUL_MARINO)
    c.rect(W - barra_w, H - barra_h, barra_w, barra_h, fill=1, stroke=0)

    # 3. Logo INSITRA superior izquierdo
    if os.path.exists(_LOGO_PATH):
        logo_h = 55
        logo_w = 55
        c.drawImage(_LOGO_PATH, 25, H - logo_h - 10,
                    width=logo_w, height=logo_h,
                    preserveAspectRatio=True, mask='auto')

    # 4. Línea vino inferior
    c.setStrokeColor(COLOR_VINO)
    c.setLineWidth(3)
    c.line(25, 30, W - 25, 30)

    # 5. Número de página + fecha (pie de página)
    c.setFont('Helvetica', 7)
    c.setFillColor(colors.HexColor('#555555'))
    fecha_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    c.drawString(25, 18, f"INSITRA — Reporte generado el {fecha_str}")
    c.drawRightString(W - 25, 18, f"Pág. {doc.page}")

    c.restoreState()


def _build_pdf_membrete(buffer, pagesize=landscape(letter)):
    """Crea un SimpleDocTemplate con márgenes que respetan el membrete."""
    return SimpleDocTemplate(
        buffer,
        pagesize=pagesize,
        topMargin=80,      # espacio para logo + barra
        bottomMargin=55,   # espacio para línea + pie
        leftMargin=35,
        rightMargin=35,
    )


def _estilos_membrete():
    """Retorna estilos de texto adaptados al membrete INSITRA."""
    styles = getSampleStyleSheet()

    titulo = ParagraphStyle(
        'InsitTitle',
        parent=styles['Heading1'],
        fontSize=20,
        spaceAfter=6,
        spaceBefore=0,
        alignment=1,          # centrado
        textColor=COLOR_AZUL_MARINO,
        fontName='Helvetica-Bold',
    )
    subtitulo = ParagraphStyle(
        'InsitSubtitle',
        parent=styles['Normal'],
        fontSize=10,
        spaceAfter=16,
        alignment=1,
        textColor=COLOR_VINO,
        fontName='Helvetica-Oblique',
    )
    seccion = ParagraphStyle(
        'InsitSection',
        parent=styles['Heading2'],
        fontSize=11,
        spaceBefore=14,
        spaceAfter=4,
        textColor=COLOR_AZUL_MARINO,
        fontName='Helvetica-Bold',
        borderPad=2,
    )
    normal = ParagraphStyle(
        'InsitNormal',
        parent=styles['Normal'],
        fontSize=9,
        textColor=colors.HexColor('#333333'),
    )
    return {'titulo': titulo, 'subtitulo': subtitulo, 'seccion': seccion, 'normal': normal}


def _tabla_style_principal():
    """TableStyle con colores INSITRA para tablas principales."""
    return TableStyle([
        ('BACKGROUND',  (0, 0), (-1, 0),  COLOR_AZUL_MARINO),
        ('TEXTCOLOR',   (0, 0), (-1, 0),  colors.white),
        ('FONTNAME',    (0, 0), (-1, 0),  'Helvetica-Bold'),
        ('FONTSIZE',    (0, 0), (-1, 0),  9),
        ('ALIGN',       (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN',      (0, 0), (-1, -1), 'MIDDLE'),
        ('BOTTOMPADDING',(0, 0),(-1, 0),  8),
        ('TOPPADDING',  (0, 0), (-1, 0),  8),
        ('BACKGROUND',  (0, 1), (-1, -1), colors.HexColor('#F4F7FB')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#EEF2F9')]),
        ('GRID',        (0, 0), (-1, -1), 0.4, colors.HexColor('#C8D4E8')),
        ('LINEBELOW',   (0, 0), (-1, 0),  1.5, COLOR_VINO),
        ('FONTSIZE',    (0, 1), (-1, -1), 8),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING',(0, 0), (-1, -1), 5),
    ])


def _kpi_row(labels_values: list, page_width: float):
    """Genera una fila de tarjetas KPI como tabla."""
    n = len(labels_values)
    col_w = (page_width - 70) / n
    header = [lv[0] for lv in labels_values]
    values = [lv[1] for lv in labels_values]
    data = [header, values]
    t = Table(data, colWidths=[col_w] * n)
    t.setStyle(TableStyle([
        ('BACKGROUND',   (0, 0), (-1, 0),  COLOR_AZUL_MARINO),
        ('TEXTCOLOR',    (0, 0), (-1, 0),  colors.white),
        ('FONTNAME',     (0, 0), (-1, 0),  'Helvetica-Bold'),
        ('FONTSIZE',     (0, 0), (-1, 0),  8),
        ('ALIGN',        (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN',       (0, 0), (-1, -1), 'MIDDLE'),
        ('BACKGROUND',   (0, 1), (-1, 1),  colors.HexColor('#EEF2F9')),
        ('TEXTCOLOR',    (0, 1), (-1, 1),  COLOR_VINO),
        ('FONTNAME',     (0, 1), (-1, 1),  'Helvetica-Bold'),
        ('FONTSIZE',     (0, 1), (-1, 1),  18),
        ('BOTTOMPADDING',(0, 0), (-1, -1), 10),
        ('TOPPADDING',   (0, 0), (-1, -1), 10),
        ('GRID',         (0, 0), (-1, -1), 0.5, colors.HexColor('#C8D4E8')),
        ('LINEBELOW',    (0, 0), (-1, 0),  1.5, COLOR_VINO),
        ('ROUNDEDCORNERS', [4]),
    ]))
    return t
# ─────────────────────────────────────────────────────────────────────────────

app = Flask(__name__)
CORS(app)

# Configuración de conexión a Neon
# Configuración de conexión al servidor Ubuntu en red local
DB_URL = "postgresql://neondb_owner:npg_XvuILHgEf72P@ep-jolly-surf-aitj3dp7-pooler.c-4.us-east-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require"

def get_db_connection():
    return psycopg2.connect(DB_URL)

# ========== DECORADOR PARA VERIFICAR PERMISOS ==========
def requiere_permiso(metodos_permitidos=None, requiere_empresa=False):
    """
    Decorador para verificar permisos según el rol:
    - super_admin: todos los permisos.
    - supervisor: solo visualización (GET).
    - emp_admin: solo visualización (GET) de su empresa.
    """
    def decorator(f):
        @functools.wraps(f)
        def decorated_function(*args, **kwargs):
            # Obtener rol y empresa de los headers (enviados por Auth.js)
            rol = request.headers.get('X-User-Rol')
            id_empresa_usuario = request.headers.get('X-User-Empresa')

            # Si no hay rol, denegar acceso
            if not rol:
                return jsonify({"error": "No autorizado: Rol no proporcionado"}), 403
            if rol == 'super_admin':
                pass
            elif rol == 'supervisor': 
                if request.method != 'GET':
                    return jsonify ({"error": "No tiene permisos para realizar la acción (solo lectura)"}), 403
                if requiere_empresa: 
                    return jsonify({"error": "Acción no permitida para este rol"}),403
            elif rol == 'emp_admin': 
                if request.method != 'GET': 
                    return jsonify({"error": "No tiene permisos para realizar esta acción "}),403
                if requiere_empresa:
                    id_empresa_ruta= kwargs.get('id_empresa')
                if not id_empresa_ruta:
                    return jsonify({"error": "ID de empresa no proporcionado en la ruta"}), 400
                if str(id_empresa_ruta) != str(id_empresa_usuario): 
                    return jsonify({"error": "No tiene permisos para acceder a los datos de esta empresa"}), 403
            else: 
                return jsonify ({"error": f"Rol '{rol}' no válido"}), 403

            return f(*args, **kwargs)
        return decorated_function
    return decorator

# ========== RUTAS PARA SERVIR ARCHIVOS HTML ==========
@app.route('/')
def servir_index():
    """Sirve la página principal"""
    return send_from_directory('.', 'index.html')

@app.route('/catalogos.html')
def servir_catalogos():
    """Sirve la página de catálogos"""
    return send_from_directory('.', 'catalogos.html')

@app.route('/crear-ticket.html')
def servir_crear_ticket():
    """Sirve la página para crear tickets"""
    return send_from_directory('.', 'crear-ticket.html')

@app.route('/registro_usuario.html')
def servir_registro_usuario():
    """Sirve la página de registro de usuarios"""
    return send_from_directory('.', 'registro_usuario.html')

@app.route('/reportes.html')
def servir_reportes():
    """Sirve la página de reportes"""
    return send_from_directory('.', 'reportes.html')

@app.route('/login.html')
def servir_login():
    """Sirve la página de login"""
    return send_from_directory('.', 'login.html')

@app.route('/clientes.html')
def servir_clientes():
    """Sirve la página de clientes"""
    return send_from_directory('.', 'clientes.html')

@app.route('/tecnicos.html')
def servir_tecnicos():
    """Sirve la página de técnicos"""
    return send_from_directory('.', 'tecnicos.html')

@app.route('/incidencias.html')
def servir_incidencias():
    """Sirve la página de incidencias"""
    return send_from_directory('.', 'incidencias.html')

# Ruta para servir archivos estáticos (CSS, JS, imágenes)
@app.route('/<path:filename>')
def servir_archivos_estaticos(filename):
    """Sirve archivos estáticos (CSS, imágenes, JS) desde la raíz"""
    if filename.endswith('.py') or filename.endswith('.pyc'):
        return "Acceso denegado", 403
    return send_from_directory('.', filename)

# ========== RUTAS API ==========

# --- 1. LOGIN ---
@app.route('/api/login', methods=['POST'])
def login():
    """
    Endpoint unificado de login que busca en las tres tablas
    """
    datos = request.json
    username = datos.get('username')
    password = datos.get('password')
    
    if not username or not password:
        return jsonify({"error": "Usuario y contraseña requeridos"}), 400
    
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Buscar en super_admin
        cur.execute("""
            SELECT id, nombre, primer_apellido, usuario, contrasena, rol, correo, activo, NULL as id_empresa
            FROM super_admin 
            WHERE usuario = %s
        """, (username,))
        usuario = cur.fetchone()
        
        # Si no está en super_admin, buscar en emp_admin
        if not usuario:
            cur.execute("""
                SELECT id, nombre, primer_apellido, usuario, contrasena, rol, correo, activo, id_empresa
                FROM emp_admin 
                WHERE usuario = %s
            """, (username,))
            usuario = cur.fetchone()
        
        # Si no está en emp_admin, buscar en supervisor
        if not usuario:
            cur.execute("""
                SELECT id, nombre, primer_apellido, usuario, contrasena, rol, correo, activo, NULL as id_empresa
                FROM supervisor 
                WHERE usuario = %s
            """, (username,))
            usuario = cur.fetchone()
        
        # Verificar si existe el usuario
        if not usuario:
            return jsonify({"error": "Usuario no encontrado"}), 401
        
        # Verificar si está activo
        if not usuario['activo']:
            return jsonify({"error": "Usuario inactivo"}), 401
        
        # Verificar contraseña
        if not bcrypt.checkpw(password.encode('utf-8'), usuario['contrasena'].encode('utf-8')):
            return jsonify({"error": "Contraseña incorrecta"}), 401
        
        # Obtener nombre completo
        nombre_completo = f"{usuario['nombre']} {usuario['primer_apellido']}"
        
        # Determinar permisos según rol
        permisos = {
            'puede_editar': usuario['rol'] == 'super_admin',
            'puede_eliminar': usuario['rol'] == 'super_admin',
            'puede_agregar': usuario['rol'] == 'super_admin',
            'visualizacion_solo': usuario['rol'] == 'supervisor',
            'empresa_filtrada': usuario['rol'] == 'emp_admin'
        }
        
        return jsonify({
            "status": "success",
            "message": "Login exitoso",
            "data": {
                "id": usuario['id'],
                "nombre": nombre_completo,
                "email": usuario['correo'],
                "usuario": usuario['usuario'],
                "rol": usuario['rol'],
                "id_empresa": usuario.get('id_empresa'),
                "permisos": permisos
            }
        })
        
    except Exception as e:
        print(f"Error en login: {str(e)}")
        return jsonify({"error": str(e)}), 500
    finally:
        if conn:
            conn.close()

# --- 2. DASHBOARD ---
# Ejemplo de cómo debe quedar el filtrado en S.py para Dashboard
@app.route('/api/dashboard-data', methods=['GET'])
def get_dashboard_data():
    rol = request.headers.get('X-User-Rol')
    id_empresa_usuario = request.headers.get('X-User-Empresa')
    
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # 1. Definición base de las consultas
        query_tickets = """
            SELECT t.codigo, t.fecha_creacion as fecha, e.empresa, t.estado
            FROM tickets t 
            LEFT JOIN cliente c ON t.id_clientes = c.id
            LEFT JOIN empresas e ON c.id_empresa = e.id
        """
        
        query_stats = """
            SELECT COUNT(*) as total,
                   COUNT(*) FILTER (WHERE estado = 'ABIERTO') as abiertas,
                   COUNT(*) FILTER (WHERE estado = 'EN ATENCIÓN') as atencion,
                   COUNT(*) FILTER (WHERE estado = 'ESPERA_REFACCION') as espera_refaccion,
                   COUNT(*) FILTER (WHERE estado = 'RESUELTO') as resueltos,
                   COUNT(*) FILTER (WHERE estado = 'CERRADO') as cerrados
            FROM tickets t
            LEFT JOIN cliente c ON t.id_clientes = c.id
        """
        
        params = []
        
        # 2. Aplicar filtros si el rol es emp_admin (SITRAQ, CODIVERSA, etc.)
        if rol == 'emp_admin' and id_empresa_usuario:
            filtro = " WHERE c.id_empresa = %s"
            query_tickets += filtro
            query_stats += filtro
            params.append(id_empresa_usuario)
        
        # 3. Finalizar y ejecutar consulta de tickets
        query_tickets += " ORDER BY t.fecha_creacion DESC"
        cur.execute(query_tickets, tuple(params))
        tickets = cur.fetchall()
        
        # 4. Ejecutar consulta de estadísticas (KPIs)
        cur.execute(query_stats, tuple(params))
        stats = cur.fetchone()
        
        return jsonify({
            "status": "success", 
            "tickets": tickets, 
            "stats": stats
        })

    except Exception as e:
        print(f"Error en dashboard: {str(e)}") # Útil para debug en consola
        return jsonify({"status": "error", "message": str(e)}), 500
        
    finally:
        if conn is not None:
            conn.close()
# --- 3. TICKETS INTERNOS ---
@app.route('/api/tickets-internos', methods=['GET'])
def get_tickets_internos():
    rol = request.headers.get('X-User-Rol')
    id_empresa_usuario = request.headers.get('X-User-Empresa')
    
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        query = """
            SELECT 
                ti.id,
                ti.codigo, 
                COALESCE(sa.nombre, 'Admin') || ' ' || COALESCE(sa.primer_apellido, '') as administrador,
                e.empresa,
                ti.num_autobus,
                TO_CHAR(ti.fecha_creacion, 'DD/MM/YYYY HH24:MI') as fecha_inicio,
                TO_CHAR(ft.fecha_cierre, 'DD/MM/YYYY HH24:MI') as fecha_fin,
                eq.equipo,
                fr.falla as falla_reportada,
                ti.estado,
                CONCAT(tec.nombre, ' ', tec.primer_apellido) as tecnico,
                s.solucion,
                ft.observacion
            FROM tickets_internos ti
            LEFT JOIN super_admin sa ON ti.id_super_admin = sa.id
            LEFT JOIN empresas e ON ti.id_empresa = e.id
            LEFT JOIN falla_reportada fr ON ti.id_falla_reportada = fr.id
            LEFT JOIN equipo eq ON fr.id_equipo = eq.id
            LEFT JOIN fichas_tecnicas ft ON ti.id = ft.id_ticket_interno
            LEFT JOIN tecnicos tec ON ft.id_tecnico = tec.id
            LEFT JOIN solucion s ON ft.id_solucion = s.id
        """
        
        params = ()
        if rol == 'emp_admin' and id_empresa_usuario:
            query += " WHERE ti.id_empresa = %s"
            params = (id_empresa_usuario,)
        
        query += " ORDER BY ti.fecha_creacion DESC;"
        
        cur.execute(query, params)
        tickets = cur.fetchall()
        
        return jsonify({
            "status": "success", 
            "data": tickets,
            "total": len(tickets)
        })
    except Exception as e:
        print(f"Error obteniendo tickets internos: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()

# --- 4. REPORTES EXTRA ---
@app.route('/api/reportes-extra', methods=['GET'])
def get_reportes_extra():
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute("""
            SELECT 
                re.codigo as codigo_extra, 
                ti.codigo as ficha_origen, 
                eq.equipo, 
                ce.elemento, 
                acc.accesorio,
                dr.descripcion as revision,
                s.solucion,
                re.observacion,
                re.tipo
            FROM reporte_extra re
            LEFT JOIN tickets_internos ti ON re.id_fichaTecnica = ti.id
            LEFT JOIN equipo eq ON re.id_equipo = eq.id
            LEFT JOIN cat_elementos ce ON re.id_cat_elementos = ce.id
            LEFT JOIN accesorios acc ON re.id_accesorios = acc.id
            LEFT JOIN detalle_revision dr ON re.id_detalle_revision = dr.id
            LEFT JOIN solucion s ON re.id_solucion = s.id
            ORDER BY re.id DESC;
        """)
        
        reportes = cur.fetchall()
        
        datos_formateados = []
        for r in reportes:
            datos_formateados.append({
                "codigo_extra": r['codigo_extra'],
                "ficha_origen": r['ficha_origen'],
                "equipo": r['equipo'],
                "elemento": r['elemento'] + (' / ' + r['accesorio'] if r['accesorio'] else ''),
                "revision": r['revision'],
                "solucion": r['solucion'],
                "observacion": r['observacion'],
                "tipo": r['tipo']
            })
        
        return jsonify({
            "status": "success", 
            "data": datos_formateados,
            "total": len(datos_formateados)
        })
    except Exception as e:
        print(f"Error obteniendo reportes extra: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()

# --- 5. CATÁLOGOS ---
@app.route('/api/catalogos/<string:nombre>', methods=['GET'])
def get_catalogo(nombre):
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    try:
        if nombre == 'empresas':
            cur.execute("SELECT id, empresa as nombre, activo FROM empresas ORDER BY empresa")
        elif nombre == 'equipos':
            cur.execute("SELECT id, equipo as nombre, activo FROM equipo ORDER BY equipo")
        elif nombre == 'especialidades':
            cur.execute("SELECT id, especialidad as nombre, activo FROM especialidad ORDER BY especialidad")
        elif nombre == 'falla_reportada' or nombre == 'fallas':
            cur.execute("SELECT id, falla, id_equipo, activo FROM falla_reportada ORDER BY falla")
        elif nombre == 'solucion' or nombre == 'soluciones':
            cur.execute("SELECT id, solucion, id_equipo, activo FROM solucion ORDER BY solucion")
        elif nombre == 'detalle_revision' or nombre == 'revisiones':
            cur.execute("SELECT id, descripcion, id_equipo, activo FROM detalle_revision ORDER BY descripcion")
        elif nombre == 'cat_elementos' or nombre == 'elementos':
            cur.execute("SELECT id, elemento, id_equipo, activo FROM cat_elementos ORDER BY elemento")
        elif nombre == 'accesorios':
            cur.execute("SELECT id, accesorio, id_equipo, activo FROM accesorios ORDER BY accesorio")
        else:
            return jsonify({"error": "Catálogo no encontrado"}), 404

        resultados = cur.fetchall()
        return jsonify(resultados)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        conn.close()

@app.route('/api/fallas-por-equipo/<int:id_equipo>', methods=['GET'])
def get_fallas_por_equipo(id_equipo):
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    try:
        print(f"🔍 Buscando fallas para equipo ID: {id_equipo}")
        
        # Consulta simplificada sin columna activo
        cur.execute("""
            SELECT id, falla 
            FROM falla_reportada 
            WHERE id_equipo = %s
            ORDER BY falla
        """, (id_equipo,))
        
        fallas = cur.fetchall()
        print(f"✅ Encontradas {len(fallas)} fallas para equipo {id_equipo}")
        
        return jsonify(fallas)
    except Exception as e:
        print(f"❌ Error en fallas-por-equipo: {str(e)}")
        return jsonify({"error": str(e)}), 500
    finally:
        conn.close()
# --- 6. CREACIÓN DE TICKET INTERNO ---
@app.route('/api/tickets/interno/crear', methods=['POST'])
@requiere_permiso(metodos_permitidos=['POST'], requiere_empresa=False)
def crear_ticket_interno():
    conn = None
    try:
        datos = request.json
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        anio_actual = datetime.now().year
        
        if not datos.get('id_empresa') or not datos.get('num_autobus') or not datos.get('id_falla'):
            return jsonify({"status": "error", "message": "Faltan datos requeridos"}), 400
            
        cur.execute("SELECT empresa FROM empresas WHERE id = %s", (datos['id_empresa'],))
        res_emp = cur.fetchone()
        if not res_emp:
            return jsonify({"status": "error", "message": "Empresa no encontrada"}), 404
            
        siglas = res_emp['empresa'][:4].upper() if res_emp else "INTE"
        
        cur.execute("SELECT COUNT(*) as count FROM tickets_internos")
        count = cur.fetchone()['count']
        nuevo_folio = f"{anio_actual}-{siglas}-I-{count + 1:05d}"

        cur.execute("""
            INSERT INTO tickets_internos 
            (id_super_admin, id_empresa, num_autobus, id_falla_reportada, codigo, estado, tipo, fecha_creacion) 
            VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            RETURNING id;
        """, (
            datos.get('id_super_admin', 1),
            datos['id_empresa'], 
            datos['num_autobus'], 
            datos['id_falla'], 
            nuevo_folio,
            'ABIERTO',
            'INTERNO'
        ))
        
        nuevo_id = cur.fetchone()['id']
        conn.commit()
        
        return jsonify({
            "status": "success", 
            "codigo": nuevo_folio,
            "id": nuevo_id,
            "message": "Ticket creado exitosamente"
        })
        
    except Exception as e:
        if conn: conn.rollback()
        print(f"Error creando ticket interno: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()
pass
# --- 7. TICKETS INTERNOS CRUD ---
@app.route('/api/tickets-internos/<int:id>/estado', methods=['PUT'])
def actualizar_estado_ticket_interno(id):
    conn = None
    try:
        datos = request.json
        nuevo_estado = datos.get('estado')
        
        if not nuevo_estado:
            return jsonify({"status": "error", "message": "Estado no proporcionado"}), 400
            
        conn = get_db_connection()
        cur = conn.cursor()
        
        cur.execute("""
            UPDATE tickets_internos 
            SET estado = %s 
            WHERE id = %s
            RETURNING id
        """, (nuevo_estado, id))
        
        resultado = cur.fetchone()
        conn.commit()
        
        if resultado:
            return jsonify({"status": "success", "message": f"Estado actualizado a {nuevo_estado}"})
        else:
            return jsonify({"status": "error", "message": "Ticket no encontrado"}), 404
            
    except Exception as e:
        if conn: conn.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()

@app.route('/api/tickets-internos/<int:id>', methods=['GET'])
def get_ticket_interno_by_id(id):
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute("""
            SELECT 
                ti.id,
                ti.codigo, 
                ti.num_autobus,
                ti.estado,
                TO_CHAR(ti.fecha_creacion, 'DD/MM/YYYY HH24:MI') as fecha_creacion,
                e.id as id_empresa,
                e.empresa,
                fr.id as id_falla,
                fr.falla,
                eq.id as id_equipo,
                eq.equipo,
                sa.id as id_super_admin,
                COALESCE(sa.nombre, 'Admin') as admin_nombre,
                COALESCE(sa.primer_apellido, '') as admin_apellido
            FROM tickets_internos ti
            LEFT JOIN super_admin sa ON ti.id_super_admin = sa.id
            LEFT JOIN empresas e ON ti.id_empresa = e.id
            LEFT JOIN falla_reportada fr ON ti.id_falla_reportada = fr.id
            LEFT JOIN equipo eq ON fr.id_equipo = eq.id
            WHERE ti.id = %s;
        """, (id,))
        
        ticket = cur.fetchone()
        
        if not ticket:
            return jsonify({"status": "error", "message": "Ticket no encontrado"}), 404
            
        return jsonify({"status": "success", "data": ticket})
        
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()

# --- 8. CLIENTES ---
@app.route('/api/clientes-detallados', methods=['GET'])
def get_clientes_detallados():
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("""
            SELECT c.id, c.id_telegram, c.nombre, c.primer_apellido, c.segundo_apellido,
                   e.empresa as nombre_empresa, c.activo
            FROM cliente c
            LEFT JOIN empresas e ON c.id_empresa = e.id
            ORDER BY c.id DESC;
        """)
        return jsonify({"status": "success", "data": cur.fetchall()})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()

@app.route('/api/clientes/<int:id>/toggle-status', methods=['POST'])
@requiere_permiso(metodos_permitidos=['POST'], requiere_empresa=False)
def toggle_cliente_status(id):
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("SELECT activo FROM cliente WHERE id = %s", (id,))
        cliente = cur.fetchone()
        
        if not cliente:
            return jsonify({"status": "error", "message": "Cliente no encontrado"}), 404
            
        nuevo_estado = not cliente['activo']
        cur.execute("UPDATE cliente SET activo = %s WHERE id = %s", (nuevo_estado, id))
        conn.commit()
        
        return jsonify({
            "status": "success",
            "nuevo_estado": nuevo_estado,
            "message": f"Cliente {'activado' if nuevo_estado else 'desactivado'} correctamente"
        })
    except Exception as e:
        if conn: conn.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()
pass
# --- 9. TÉCNICOS ---
@app.route('/api/tecnicos-detallados', methods=['GET'])
def get_tecnicos_detallados():
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("""
            SELECT t.id, t.id_telegram, t.nombre, t.primer_apellido, t.segundo_apellido,
                   e.especialidad as nombre_especialidad, t.activo
            FROM tecnicos t
            LEFT JOIN especialidad e ON t.id_especialidad = e.id
            ORDER BY t.id DESC;
        """)
        return jsonify({"status": "success", "data": cur.fetchall()})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()

@app.route('/api/tecnicos/<int:id>/toggle-status', methods=['POST'])
@requiere_permiso(metodos_permitidos=['POST'], requiere_empresa=False)
def toggle_tecnico_status(id):
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("SELECT activo FROM tecnicos WHERE id = %s", (id,))
        tecnico = cur.fetchone()
        
        if not tecnico:
            return jsonify({"status": "error", "message": "Técnico no encontrado"}), 404
            
        nuevo_estado = not tecnico['activo']
        cur.execute("UPDATE tecnicos SET activo = %s WHERE id = %s", (nuevo_estado, id))
        conn.commit()
        
        return jsonify({
            "status": "success",
            "nuevo_estado": nuevo_estado,
            "message": f"Técnico {'activado' if nuevo_estado else 'desactivado'} correctamente"
        })
    except Exception as e:
        if conn: conn.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()
pass
# --- 10. INCIDENCIAS (FICHAS TÉCNICAS) ---
@app.route('/api/fichas-completas', methods=['GET'])
def get_fichas_completas():
    rol = request.headers.get('X-User-Rol')
    id_empresa_usuario = request.headers.get('X-User-Empresa')
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)

        query = """
            SELECT ft.id,
                   t.codigo as ticket_cod,
                   e.empresa as empresa_nombre,
                   CONCAT(tec.nombre, ' ', tec.primer_apellido) as tecnico,
                   eq.equipo as equipo_nombre,
                   fr.falla as falla_reportada,
                   s.solucion as detalle_solucion,
                   t.estado,
                   ft.evidencia_url,
                   ft.fecha_inicio
            FROM fichas_tecnicas ft
            LEFT JOIN tickets t ON ft.id_ticket = t.id
            LEFT JOIN cliente c ON t.id_clientes = c.id
            LEFT JOIN empresas e ON c.id_empresa = e.id
            LEFT JOIN tecnicos tec ON ft.id_tecnico = tec.id
            LEFT JOIN falla_reportada fr ON t.id_falla_reportada = fr.id
            LEFT JOIN equipo eq ON fr.id_equipo = eq.id
            LEFT JOIN solucion s ON ft.id_solucion = s.id
        """

        params = []
        if rol == 'emp_admin' and id_empresa_usuario:
            query += " WHERE c.id_empresa = %s"
            params.append(id_empresa_usuario)

        query += " ORDER BY ft.fecha_inicio DESC NULLS LAST;"

        print("Query:", query)  # Para depurar
        print("Params:", params)
        cur.execute(query, params)
        fichas = cur.fetchall()
        print("Número de fichas:", len(fichas))

        return jsonify({"status": "success", "data": fichas})
    except Exception as e:
        print("Error en get_fichas_completas:", str(e))
        import traceback
        traceback.print_exc()  # Imprime el error completo
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn:
            conn.close()
# --- 11. EVIDENCIAS (CLOUDINARY) ---
@app.route('/api/upload-evidencia', methods=['POST'])
def upload_evidencia():
    cloudinary.config(
        cloud_name='dnfx1hrw1',
        api_key='718896728199423',
        api_secret='n7y6f0_Ps3I79vJgaz6pDuplc2E',
        secure=True
    )
    try:
        if 'file' not in request.files:
            return jsonify({"status": "error", "message": "No se envió ningún archivo"}), 400
        file = request.files['file']
        upload_result = cloudinary.uploader.upload(file, folder="incidencias/")
        return jsonify({"status": "success", "url": upload_result['secure_url']})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

# --- 12. ADMINISTRACIÓN DE USUARIOS ---
@app.route('/api/admin/usuarios', methods=['POST'])
@requiere_permiso(metodos_permitidos=['POST'], requiere_empresa=False)
def registrar_usuario():
    """
    Registra un usuario en la tabla correspondiente según su rol
    """
    datos = request.json
    conn = None
    
    try:
        # Validar datos requeridos
        campos_requeridos = ['nombre', 'primer_apellido', 'email', 'username', 'rol', 'password']
        for campo in campos_requeridos:
            if not datos.get(campo):
                return jsonify({"error": f"El campo {campo} es requerido"}), 400
        
        rol = datos.get('rol')
        password = datos.get('password')
        
        # Validar longitud de contraseña
        if len(password) < 8:
            return jsonify({"error": "La contraseña debe tener al menos 8 caracteres"}), 400
        
        # Encriptar contraseña
        password_hash = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        
        conn = get_db_connection()
        cur = conn.cursor()
        
        # Registrar según el rol
        if rol == 'super_admin':
            # Verificar si el usuario ya existe
            cur.execute("SELECT id FROM super_admin WHERE usuario = %s OR correo = %s", 
                       (datos['username'], datos['email']))
            if cur.fetchone():
                return jsonify({"error": "El nombre de usuario o email ya existe"}), 400
            
            cur.execute("""
                INSERT INTO super_admin 
                (nombre, primer_apellido, segundo_apellido, usuario, contrasena, rol, correo, activo, id_empresa) 
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            """, (
                datos['nombre'], 
                datos['primer_apellido'], 
                datos.get('segundo_apellido'), 
                datos['username'], 
                password_hash, 
                'super_admin', 
                datos['email'], 
                True,
                datos.get('id_empresa')
            ))
            
        elif rol == 'emp_admin':
            if not datos.get('id_empresa'):
                return jsonify({"error": "El administrador de empresa debe tener una empresa asignada"}), 400
            
            cur.execute("SELECT id FROM emp_admin WHERE id_empresa = %s", (datos['id_empresa'],))
            if cur.fetchone():
                return jsonify({"error": "Esta empresa ya tiene un administrador asignado"}), 400
            
            cur.execute("SELECT id FROM emp_admin WHERE usuario = %s OR correo = %s", 
                       (datos['username'], datos['email']))
            if cur.fetchone():
                return jsonify({"error": "El nombre de usuario o email ya existe"}), 400
            
            cur.execute("""
                INSERT INTO emp_admin 
                (id_empresa, nombre, primer_apellido, segundo_apellido, usuario, contrasena, rol, correo, activo, created_at, updated_at) 
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
                RETURNING id
            """, (
                datos['id_empresa'],
                datos['nombre'], 
                datos['primer_apellido'], 
                datos.get('segundo_apellido'), 
                datos['username'], 
                password_hash, 
                'emp_admin', 
                datos['email'], 
                True
            ))
            
        elif rol == 'supervisor':
            cur.execute("SELECT id FROM supervisor WHERE usuario = %s OR correo = %s", 
                       (datos['username'], datos['email']))
            if cur.fetchone():
                return jsonify({"error": "El nombre de usuario o email ya existe"}), 400
            
            cur.execute("""
                INSERT INTO supervisor 
                (nombre, primer_apellido, segundo_apellido, usuario, contrasena, rol, correo, activo) 
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            """, (
                datos['nombre'], 
                datos['primer_apellido'], 
                datos.get('segundo_apellido'), 
                datos['username'], 
                password_hash, 
                'supervisor', 
                datos['email'], 
                True
            ))
            
        else:
            return jsonify({"error": f"Rol no válido: {rol}"}), 400
        
        nuevo_id = cur.fetchone()[0]
        conn.commit()
        
        return jsonify({
            "status": "success", 
            "message": f"Usuario {rol} registrado correctamente",
            "id": nuevo_id
        }), 201
        
    except Exception as e:
        if conn:
            conn.rollback()
        print(f"Error en registro de usuario: {str(e)}")
        return jsonify({"error": str(e)}), 500
    finally:
        if conn:
            cur.close()
            conn.close()
pass
@app.route('/api/admin/usuarios', methods=['GET'])
def obtener_todos_los_usuarios():
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Obtener super_admins
        cur.execute("""
            SELECT 
                id, 
                nombre, 
                primer_apellido, 
                segundo_apellido,
                usuario,
                correo,
                rol,
                activo,
                id_empresa,
                NULL as nombre_empresa
            FROM super_admin
        """)
        super_admins = cur.fetchall()
        
        # Obtener emp_admins con nombre de empresa
        cur.execute("""
            SELECT 
                ea.id, 
                ea.nombre, 
                ea.primer_apellido, 
                ea.segundo_apellido,
                ea.usuario,
                ea.correo,
                ea.rol,
                ea.activo,
                ea.id_empresa,
                e.empresa as nombre_empresa
            FROM emp_admin ea
            LEFT JOIN empresas e ON ea.id_empresa = e.id
        """)
        emp_admins = cur.fetchall()
        
        # Obtener supervisores
        cur.execute("""
            SELECT 
                id, 
                nombre, 
                primer_apellido, 
                segundo_apellido,
                usuario,
                correo,
                rol,
                activo,
                NULL as id_empresa,
                NULL as nombre_empresa
            FROM supervisor
        """)
        supervisores = cur.fetchall()
        
        # Combinar todos los usuarios
        todos_usuarios = super_admins + emp_admins + supervisores
        
        # Ordenar por nombre
        todos_usuarios.sort(key=lambda x: x['nombre'] or '')
        
        return jsonify(todos_usuarios)
        
    except Exception as e:
        print(f"Error obteniendo usuarios: {str(e)}")
        return jsonify({"error": str(e)}), 500
    finally:
        if conn:
            conn.close()

@app.route('/api/admin/usuarios/<int:id>/estado', methods=['PUT'])
def cambiar_estado_usuario(id):
    datos = request.json
    rol = datos.get('rol')
    
    if not rol:
        return jsonify({"error": "Rol no especificado"}), 400
    
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        # Determinar qué tabla actualizar según el rol
        if rol == 'super_admin':
            tabla = 'super_admin'
        elif rol == 'emp_admin':
            tabla = 'emp_admin'
        elif rol == 'supervisor':
            tabla = 'supervisor'
        else:
            return jsonify({"error": f"Rol no válido: {rol}"}), 400
        
        # Cambiar estado
        cur.execute(f"""
            UPDATE {tabla} 
            SET activo = NOT activo 
            WHERE id = %s 
            RETURNING activo
        """, (id,))
        
        resultado = cur.fetchone()
        
        if not resultado:
            return jsonify({"error": "Usuario no encontrado"}), 404
        
        nuevo_estado = resultado[0]
        conn.commit()
        
        return jsonify({
            "status": "success",
            "message": f"Usuario {'activado' if nuevo_estado else 'desactivado'} correctamente",
            "activo": nuevo_estado
        })
        
    except Exception as e:
        if conn:
            conn.rollback()
        print(f"Error cambiando estado: {str(e)}")
        return jsonify({"error": str(e)}), 500
    finally:
        if conn:
            cur.close()
            conn.close()

# --- 13. REPORTES GENERALES ---
# Agrega o actualiza este endpoint en tu archivo S.py

@app.route('/api/reportes/general', methods=['GET'])
@requiere_permiso()
def get_reporte_general_neon():
    rol = request.headers.get('X-User-Rol')
    id_empresa_usuario = request.headers.get('X-User-Empresa')
    
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Filtro de seguridad por empresa
        where_clause = ""
        params = []
        if rol == 'emp_admin' and id_empresa_usuario:
            where_clause = " WHERE c.id_empresa = %s "
            params.append(id_empresa_usuario)

        # Consulta maestra: une fichas_tecnicas con todas sus referencias
        query = f"""
            SELECT 
                ft.id,
                t.codigo as ticket_cod,
                e.empresa as empresa_nombre,
                CONCAT(tec.nombre, ' ', tec.primer_apellido) as tecnico_nombre,
                eq.equipo as equipo_nombre,
                fr.falla as falla_reportada,
                s.solucion as detalle_solucion,
                t.estado,
                ft.fecha_inicio,
                ft.fecha_cierre,
                ft.observacion
            FROM fichas_tecnicas ft
            JOIN tickets t ON ft.id_ticket = t.id
            JOIN cliente c ON t.id_clientes = c.id
            JOIN empresas e ON c.id_empresa = e.id
            LEFT JOIN tecnicos tec ON ft.id_tecnico = tec.id
            LEFT JOIN falla_reportada fr ON t.id_falla_reportada = fr.id
            LEFT JOIN equipo eq ON fr.id_equipo = eq.id
            LEFT JOIN solucion s ON ft.id_solucion = s.id
            {where_clause}
            ORDER BY ft.fecha_inicio DESC;
        """
        
        cur.execute(query, tuple(params))
        fichas = cur.fetchall()
        
        # Contar reportes extra para el KPI
        cur.execute("SELECT COUNT(*) as total FROM reporte_extra")
        total_extras = cur.fetchone()['total']

        return jsonify({
            "status": "success",
            "data": fichas,
            "total_extras": total_extras
        })
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()
# --- 14. REPORTE POR EMPRESA ---
@app.route('/api/reportes/empresa/<int:id_empresa>', methods=['GET'])
def get_reporte_por_empresa(id_empresa):
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)

        # Verificar empresa
        cur.execute("SELECT id, empresa FROM empresas WHERE id = %s", (id_empresa,))
        empresa = cur.fetchone()
        
        if not empresa:
            return jsonify({"status": "error", "message": "Empresa no encontrada"}), 404

        # KPIs de la empresa
        cur.execute("""
            SELECT
                (SELECT COUNT(*) FROM tickets_internos WHERE id_empresa = %s) as total_int,
                (SELECT COUNT(*) FROM tickets t JOIN cliente c ON t.id_clientes = c.id WHERE c.id_empresa = %s) as total_ext,
                (SELECT COUNT(*) FROM tickets_internos WHERE id_empresa = %s AND estado = 'ABIERTO') as int_abiertos,
                (SELECT COUNT(*) FROM tickets t JOIN cliente c ON t.id_clientes = c.id WHERE c.id_empresa = %s AND t.estado = 'ABIERTO') as ext_abiertos,
                (SELECT COUNT(*) FROM tickets_internos WHERE id_empresa = %s AND estado = 'RESUELTO') as int_resueltos,
                (SELECT COUNT(*) FROM tickets t JOIN cliente c ON t.id_clientes = c.id WHERE c.id_empresa = %s AND t.estado = 'RESUELTO') as ext_resueltos
        """, (id_empresa, id_empresa, id_empresa, id_empresa, id_empresa, id_empresa))
        
        kpis = cur.fetchone()
        
        total_tickets = (kpis['total_int'] or 0) + (kpis['total_ext'] or 0)
        total_abiertos = (kpis['int_abiertos'] or 0) + (kpis['ext_abiertos'] or 0)
        total_resueltos = (kpis['int_resueltos'] or 0) + (kpis['ext_resueltos'] or 0)

        # Tickets de la empresa
        cur.execute("""
            (SELECT 'EXTERNO' as tipo, t.codigo, TO_CHAR(t.fecha_creacion, 'DD/MM/YYYY HH24:MI') as fecha, 
                    CONCAT(c.nombre, ' ', c.primer_apellido) as cliente, t.estado
             FROM tickets t
             JOIN cliente c ON t.id_clientes = c.id
             WHERE c.id_empresa = %s)
            UNION ALL
            (SELECT 'INTERNO' as tipo, ti.codigo, TO_CHAR(ti.fecha_creacion, 'DD/MM/YYYY HH24:MI') as fecha, 
                    CONCAT(sa.nombre, ' ', sa.primer_apellido) as admin, ti.estado
             FROM tickets_internos ti
             LEFT JOIN super_admin sa ON ti.id_super_admin = sa.id
             WHERE ti.id_empresa = %s)
            ORDER BY fecha DESC;
        """, (id_empresa, id_empresa))
        
        tickets = cur.fetchall()

        response_data = {
            "empresa": empresa['empresa'],
            "kpis": {
                "total_tickets": total_tickets,
                "abiertos": total_abiertos,
                "resueltos": total_resueltos
            },
            "tickets": tickets
        }

        return jsonify({"status": "success", "data": response_data})

    except Exception as e:
        print(f"Error en reporte por empresa: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()

# --- 15. CATÁLOGOS CRUD COMPLETO ---
@app.route('/api/catalogos/<tabla>', methods=['GET'])
def obtener_catalogos(tabla):
    mapeo_tablas = {
        'equipo': {'tabla': 'equipo', 'columna': 'equipo'},
        'empresas': {'tabla': 'empresas', 'columna': 'empresa'},
        'falla_reportada': {'tabla': 'falla_reportada', 'columna': 'falla'},
        'fallas': {'tabla': 'falla_reportada', 'columna': 'falla'},
        'solucion': {'tabla': 'solucion', 'columna': 'solucion'},
        'soluciones': {'tabla': 'solucion', 'columna': 'solucion'},
        'detalle_revision': {'tabla': 'detalle_revision', 'columna': 'descripcion'},
        'revisiones': {'tabla': 'detalle_revision', 'columna': 'descripcion'},
        'cat_elementos': {'tabla': 'cat_elementos', 'columna': 'elemento'},
        'elementos': {'tabla': 'cat_elementos', 'columna': 'elemento'},
        'accesorios': {'tabla': 'accesorios', 'columna': 'accesorio'},
        'especialidad': {'tabla': 'especialidad', 'columna': 'especialidad'},
        'especialidades': {'tabla': 'especialidad', 'columna': 'especialidad'}
    }
    
    if tabla not in mapeo_tablas:
        return jsonify({"error": f"Catálogo '{tabla}' no válido"}), 400

    config = mapeo_tablas[tabla]
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    try:
        cur.execute("""
            SELECT EXISTS (
                SELECT 1 
                FROM information_schema.columns 
                WHERE table_name = %s AND column_name = 'activo'
            )
        """, (config['tabla'],))
        tiene_activo = cur.fetchone()['exists']
        
        if tiene_activo:
            query = f"SELECT id, {config['columna']} as nombre, activo FROM {config['tabla']} ORDER BY id DESC"
        else:
            query = f"SELECT id, {config['columna']} as nombre, true as activo FROM {config['tabla']} ORDER BY id DESC"
            
        cur.execute(query)
        resultados = cur.fetchall()
        
        items = []
        for row in resultados:
            item = dict(row)
            if config['columna'] == 'falla':
                item['falla'] = item['nombre']
            elif config['columna'] == 'solucion':
                item['solucion'] = item['nombre']
            elif config['columna'] == 'descripcion':
                item['descripcion'] = item['nombre']
            elif config['columna'] == 'elemento':
                item['elemento'] = item['nombre']
            elif config['columna'] == 'accesorio':
                item['accesorio'] = item['nombre']
            elif config['columna'] == 'empresa':
                item['empresa'] = item['nombre']
            elif config['columna'] == 'especialidad':
                item['especialidad'] = item['nombre']
            items.append(item)
            
        return jsonify(items)
        
    except Exception as e:
        print(f"Error en catálogo {tabla}: {str(e)}")
        return jsonify({"error": str(e)}), 500
    finally:
        conn.close()

@app.route('/api/catalogos/<tabla>', methods=['POST'])
@requiere_permiso(metodos_permitidos=['POST'], requiere_empresa=False)
def agregar_catalogo(tabla):
    mapeo_tablas = {
        'equipo': {'tabla': 'equipo', 'columna': 'equipo'},
        'empresas': {'tabla': 'empresas', 'columna': 'empresa'},
        'falla_reportada': {'tabla': 'falla_reportada', 'columna': 'falla'},
        'fallas': {'tabla': 'falla_reportada', 'columna': 'falla'},
        'solucion': {'tabla': 'solucion', 'columna': 'solucion'},
        'soluciones': {'tabla': 'solucion', 'columna': 'solucion'},
        'detalle_revision': {'tabla': 'detalle_revision', 'columna': 'descripcion'},
        'revisiones': {'tabla': 'detalle_revision', 'columna': 'descripcion'},
        'cat_elementos': {'tabla': 'cat_elementos', 'columna': 'elemento'},
        'elementos': {'tabla': 'cat_elementos', 'columna': 'elemento'},
        'accesorios': {'tabla': 'accesorios', 'columna': 'accesorio'},
        'especialidad': {'tabla': 'especialidad', 'columna': 'especialidad'},
        'especialidades': {'tabla': 'especialidad', 'columna': 'especialidad'}
    }
    
    if tabla not in mapeo_tablas:
        return jsonify({"error": f"Catálogo '{tabla}' no válido"}), 400

    config = mapeo_tablas[tabla]
    datos = request.json
    nombre = datos.get('nombre')
    
    if not nombre:
        return jsonify({"error": "El nombre es requerido"}), 400

    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        if config['tabla'] == 'equipo' and datos.get('id_especialidad'):
            cur.execute(
                f"INSERT INTO {config['tabla']} ({config['columna']}, id_especialidad, activo) VALUES (%s, %s, true)",
                (nombre, datos.get('id_especialidad'))
            )
        elif config['tabla'] in ['falla_reportada', 'cat_elementos', 'accesorios', 'detalle_revision', 'solucion']:
            if not datos.get('id_equipo'):
                return jsonify({"error": "Se requiere id_equipo para este catálogo"}), 400
            
            cur.execute(
                f"INSERT INTO {config['tabla']} ({config['columna']}, id_equipo, activo) VALUES (%s, %s, true)",
                (nombre, datos.get('id_equipo'))
            )
        else:
            cur.execute(
                f"INSERT INTO {config['tabla']} ({config['columna']}, activo) VALUES (%s, true)",
                (nombre,)
            )
            
        conn.commit()
        
        cur.execute("SELECT LASTVAL() as id")
        nuevo_id = cur.fetchone()[0]
        
        return jsonify({
            "status": "success", 
            "message": "Registro agregado correctamente",
            "id": nuevo_id
        }), 201
        
    except Exception as e:
        conn.rollback()
        print(f"Error agregando a {tabla}: {str(e)}")
        return jsonify({"error": str(e)}), 500
    finally:
        conn.close()
pass
@app.route('/api/catalogos/<tabla>/<int:id>', methods=['PUT'])
def actualizar_catalogo(tabla, id):
    datos = request.json
    nombre = datos.get('nombre')
    if not nombre:
        return jsonify({"error": "El nombre es requerido"}), 400
        
    col_map = {
        'equipo': 'equipo', 'empresas': 'empresa', 'falla_reportada': 'falla',
        'solucion': 'solucion', 'detalle_revision': 'descripcion', 'cat_elementos': 'elemento',
        'especialidad': 'especialidad', 'accesorios': 'accesorio'
    }
    
    if tabla not in col_map:
        return jsonify({"error": "Catálogo no válido"}), 400

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        columna = col_map[tabla]
        cur.execute(f"UPDATE {tabla} SET {columna} = %s WHERE id = %s", (nombre, id))
        conn.commit()
        return jsonify({"status": "success", "message": "Registro actualizado correctamente"})
    except Exception as e:
        conn.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        conn.close()

@app.route('/api/catalogos/<tabla>/<int:id>/toggle', methods=['POST'])
@requiere_permiso(metodos_permitidos=['POST'], requiere_empresa=False)
def toggle_catalogo(tabla, id):
    mapeo_tablas = {
        'equipo': 'equipo',
        'empresas': 'empresas',
        'falla_reportada': 'falla_reportada',
        'fallas': 'falla_reportada',
        'solucion': 'solucion',
        'soluciones': 'solucion',
        'detalle_revision': 'detalle_revision',
        'revisiones': 'detalle_revision',
        'cat_elementos': 'cat_elementos',
        'elementos': 'cat_elementos',
        'accesorios': 'accesorios',
        'especialidad': 'especialidad',
        'especialidades': 'especialidad'
    }
    
    if tabla not in mapeo_tablas:
        return jsonify({"error": "Catálogo no válido"}), 400
        
    tabla_real = mapeo_tablas[tabla]
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        cur.execute(f"UPDATE {tabla_real} SET activo = NOT activo WHERE id = %s RETURNING activo", (id,))
        resultado = cur.fetchone()
        
        if not resultado:
            return jsonify({"error": "Registro no encontrado"}), 404
            
        nuevo_estado = resultado[0]
        conn.commit()
        
        return jsonify({
            "status": "success", 
            "activo": nuevo_estado,
            "message": f"Registro {'activado' if nuevo_estado else 'desactivado'} correctamente"
        })
        
    except Exception as e:
        conn.rollback()
        print(f"Error toggling {tabla}: {str(e)}")
        return jsonify({"error": str(e)}), 500
    finally:
        conn.close()
pass
@app.route('/api/catalogos/equipos-con-especialidades', methods=['GET'])
def get_equipos_con_especialidades():
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    try:
        cur.execute("""
            SELECT e.id, e.equipo, es.id as id_especialidad, es.especialidad
            FROM equipo e
            LEFT JOIN especialidad es ON e.id_especialidad = es.id
            WHERE e.activo = true
            ORDER BY e.equipo
        """)
        return jsonify(cur.fetchall())
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        conn.close()

# --- 16. GENERACIÓN DE PDF ---
@app.route('/api/reportes/general/pdf', methods=['GET'])
def generar_pdf_reporte_general():
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)

        # Obtener datos para el PDF
        cur.execute("""
            SELECT
                (SELECT COUNT(*) FROM tickets) as total_tickets_ext,
                (SELECT COUNT(*) FROM tickets_internos) as total_tickets_int,
                (SELECT COUNT(*) FROM tickets WHERE estado = 'ABIERTO') as ext_abiertos,
                (SELECT COUNT(*) FROM tickets_internos WHERE estado = 'ABIERTO') as int_abiertos,
                (SELECT COUNT(*) FROM tickets WHERE estado = 'RESUELTO') as ext_resueltos,
                (SELECT COUNT(*) FROM tickets_internos WHERE estado = 'RESUELTO') as int_resueltos;
        """)
        stats = cur.fetchone()
        
        total_tickets = (stats['total_tickets_ext'] or 0) + (stats['total_tickets_int'] or 0)
        
        # Crear PDF
        buffer = BytesIO()
        doc = _build_pdf_membrete(buffer, pagesize=landscape(letter))
        elements = []
        styles = getSampleStyleSheet()
        
        elements.append(Paragraph("Reporte General de Incidencias", styles['Heading1']))
        elements.append(Paragraph(f"Generado el {datetime.now().strftime('%d/%m/%Y %H:%M')}", styles['Normal']))
        elements.append(Spacer(1, 0.2*inch))
        
        elements.append(Paragraph(f"Total de Tickets: {total_tickets}", styles['Normal']))
        
        doc.build(elements, onFirstPage=_membrete_callback, onLaterPages=_membrete_callback)
        buffer.seek(0)
        
        return send_file(
            buffer,
            as_attachment=True,
            download_name=f"reporte_general_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf",
            mimetype='application/pdf'
        )
        
    except Exception as e:
        print(f"Error generando PDF: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()

@app.route('/api/reportes/empresa/<int:id_empresa>/pdf', methods=['GET'])
def generar_pdf_reporte_empresa(id_empresa):
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)

        cur.execute("SELECT empresa FROM empresas WHERE id = %s", (id_empresa,))
        empresa_row = cur.fetchone()
        if not empresa_row:
            return jsonify({"status": "error", "message": "Empresa no encontrada"}), 404
            
        nombre_empresa = empresa_row['empresa']

        # Crear PDF
        buffer = BytesIO()
        doc = _build_pdf_membrete(buffer, pagesize=landscape(letter))
        elements = []
        styles = getSampleStyleSheet()
        
        elements.append(Paragraph(f"Reporte de Empresa: {nombre_empresa}", styles['Heading1']))
        elements.append(Paragraph(f"Generado el {datetime.now().strftime('%d/%m/%Y %H:%M')}", styles['Normal']))
        
        doc.build(elements, onFirstPage=_membrete_callback, onLaterPages=_membrete_callback)
        buffer.seek(0)
        
        nombre_archivo = nombre_empresa.replace(' ', '_')
        return send_file(
            buffer,
            as_attachment=True,
            download_name=f"reporte_{nombre_archivo}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf",
            mimetype='application/pdf'
        )
        
    except Exception as e:
        print(f"Error generando PDF empresa: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()

@app.route('/api/ticket/<string:codigo>/pdf', methods=['GET'])
def generar_pdf_ticket(codigo):
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter)
    elements = []
    styles = getSampleStyleSheet()
    
    elements.append(Paragraph(f"Ticket: {codigo}", styles['Heading1']))
    doc.build(elements)
    buffer.seek(0)
    
    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"ticket_{codigo}.pdf",
        mimetype='application/pdf'
    )

@app.route('/api/reportes/general/pdf-graficas', methods=['GET'])
def generar_pdf_reporte_general_con_graficas():
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Obtener datos
        cur.execute("""
            SELECT
                (SELECT COUNT(*) FROM tickets) as total_tickets_ext,
                (SELECT COUNT(*) FROM tickets_internos) as total_tickets_int
        """)
        kpi_data = cur.fetchone()
        
        total_tickets = (kpi_data['total_tickets_ext'] or 0) + (kpi_data['total_tickets_int'] or 0)
        
        # Crear PDF
        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=landscape(letter))
        elements = []
        styles = getSampleStyleSheet()
        
        elements.append(Paragraph("REPORTE GENERAL CON GRÁFICAS", styles['Heading1']))
        elements.append(Spacer(1, 0.1*inch))
        
        elements.append(Paragraph(f"Total de Tickets: {total_tickets}", styles['Normal']))
        
        doc.build(elements)
        buffer.seek(0)
        
        return send_file(
            buffer,
            as_attachment=True,
            download_name=f"reporte_graficas_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf",
            mimetype='application/pdf'
        )
        
    except Exception as e:
        print(f"Error generando PDF con gráficas: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if conn: conn.close()

if __name__ == '__main__':
    # print("🚀 Servidor iniciado en http://localhost:5000")
    print("🚀 Servidor iniciado en http://192.168.1.209:5000")
    print("📋 Endpoints disponibles:")
    print("   - GET  / (index.html)")
    print("   - GET  /catalogos.html")
    print("   - GET  /crear-ticket.html")
    print("   - GET  /registro_usuario.html")
    print("   - GET  /reportes.html")
    print("   - GET  /login.html")
    print("   - GET  /clientes.html")
    print("   - GET  /tecnicos.html")
    print("   - GET  /incidencias.html")
    print("   - POST /api/login")
    print("   - GET  /api/dashboard-data")
    print("   - GET  /api/tickets-internos")
    print("   - GET  /api/reportes-extra")
    print("   - GET  /api/catalogos/<nombre>")
    print("   - POST /api/tickets/interno/crear")
    print("   - GET  /api/clientes-detallados")
    print("   - GET  /api/tecnicos-detallados")
    print("   - GET  /api/fichas-completas")
    print("   - POST /api/upload-evidencia")
    print("   - POST /api/admin/usuarios")
    print("   - GET  /api/admin/usuarios")
    print("   - PUT  /api/admin/usuarios/<id>/estado")
    print("   - GET  /api/reportes/general")
    print("   - GET  /api/reportes/empresa/<id>")
    print("   - GET  /api/reportes/general/pdf")
    print("   - GET  /api/reportes/empresa/<id>/pdf")
    print("   - GET  /api/ticket/<codigo>/pdf")
    print("   - GET  /api/reportes/general/pdf-graficas")
    app.run(host='0.0.0.0', debug=True, port=5000)