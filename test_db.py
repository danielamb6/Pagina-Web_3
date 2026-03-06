import psycopg2

try:
    conn = psycopg2.connect(
        host="192.168.1.70",
        port=5432,
        database="incidencias_db",
        user="usuario_chatbot",
        password="incidencias2026"
    )
    print("✅ Conexión exitosa")
    conn.close()
except Exception as e:
    print(f"❌ Error: {e}")