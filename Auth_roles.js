// ==========================================
// AUTH-ROLES.JS — Control de Acceso por Rol
// ==========================================
// Roles: super_admin | emp_admin | supervisor

const ROLES = {
    SUPER_ADMIN: 'super_admin',
    EMP_ADMIN:   'emp_admin',
    SUPERVISOR:  'supervisor'
};

// Páginas BLOQUEADAS para emp_admin (redirige a index.html)
const BLOQUEADAS_EMP_ADMIN = [
    'crear-ticket.html', 'registro_usuario.html',
    'Registro de usuario.html', 'clientes.html',
    'tecnicos.html', 'catalogos.html'
];

// ==========================================
// INICIALIZACIÓN — llamar en cada página
// ==========================================
function inicializarSeguridad() {
    const sesionStr = localStorage.getItem('sesion');
    if (!sesionStr) { window.location.href = 'login.html'; return null; }

    let sesion;
    try { sesion = JSON.parse(sesionStr); }
    catch (e) { localStorage.removeItem('sesion'); window.location.href = 'login.html'; return null; }

    const rol = sesion.rol;
    const pagina = window.location.pathname.split('/').pop() || 'index.html';

    // Bloquear acceso directo por URL para emp_admin
    if (rol === ROLES.EMP_ADMIN) {
        if (BLOQUEADAS_EMP_ADMIN.some(p => pagina.toLowerCase() === p.toLowerCase())) {
            window.location.href = 'index.html';
            return null;
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        _aplicarMenu(rol);
        _aplicarBotones(rol, pagina);
        _mostrarUsuario(sesion);
        _activarFiltroEmpresa(rol, sesion.id_empresa);
    });

    return sesion;
}

// ==========================================
// MENÚ LATERAL
// ==========================================
function _aplicarMenu(rol) {
    if (rol === ROLES.SUPER_ADMIN) return;

    document.querySelectorAll('.menu-link, .sidebar a').forEach(link => {
        const href = (link.getAttribute('href') || '').split('?')[0].split('/').pop();
        if (rol === ROLES.EMP_ADMIN && BLOQUEADAS_EMP_ADMIN.some(p => p.toLowerCase() === href.toLowerCase())) {
            const li = link.closest('li') || link.parentElement;
            if (li) li.style.display = 'none';
        }
        // Para supervisor, también ocultar las mismas páginas (solo lectura)
        if (rol === ROLES.SUPERVISOR && BLOQUEADAS_EMP_ADMIN.some(p => p.toLowerCase() === href.toLowerCase())) {
            const li = link.closest('li') || link.parentElement;
            if (li) li.style.display = 'none';
        }
    });
}

// ==========================================
// BOTONES — supervisor y emp_admin no tienen botones de acción
// ==========================================
function _aplicarBotones(rol, pagina) {
    // Para super_admin, no se oculta nada
    if (rol === ROLES.SUPER_ADMIN) return;

    // Para emp_admin y supervisor, ocultar todos los botones que no sean de navegación/refresco/exportación
    const ocultarBotones = () => {
        document.querySelectorAll('button, input[type="submit"], input[type="button"]').forEach(btn => {
            const id    = (btn.id || '').toLowerCase();
            const clase = (btn.className || '').toLowerCase();
            const texto = (btn.textContent || '').toLowerCase().trim();

            // Permitir solo botones de navegación, refrescar, exportar, logout
            const esPermitido = (
                id.includes('logout') || id.includes('refrescar') || id.includes('exportar') ||
                clase.includes('btn-refrescar') || clase.includes('btn-export') || clase.includes('btn-print') ||
                texto.includes('salir') || texto.includes('exportar') || texto.includes('refrescar') || texto.includes('imprimir')
            );

            if (!esPermitido) {
                btn.style.display = 'none';
                btn.disabled = true;
            }
        });

        // Ocultar formularios de creación/edición (los que tengan submit)
        document.querySelectorAll('form').forEach(form => {
            const tieneSubmit = form.querySelector('[type="submit"]') || 
                                form.id?.includes('form-') || 
                                form.className?.includes('form-crear');
            const esFiltro = form.id?.includes('filtro') || form.className?.includes('filtro');
            if (tieneSubmit && !esFiltro) {
                form.style.display = 'none';
            }
        });
    };

    ocultarBotones();
    setTimeout(ocultarBotones, 800);   // re-aplicar tras cargas asíncronas
    setTimeout(ocultarBotones, 2500);
}

// ==========================================
// FILTRO AUTOMÁTICO DE EMPRESA para emp_admin
// ==========================================
function _activarFiltroEmpresa(rol, idEmpresa) {
    if (rol !== ROLES.EMP_ADMIN || !idEmpresa) return;

    // Bloquear el selector de empresa en todos los filtros
    const selectores = ['#f-empresa', '#select-empresa-reporte', '#int-id-empresa'];
    selectores.forEach(sel => {
        const el = document.querySelector(sel);
        if (!el) return;

        // Observar cuando se llene dinámicamente
        const observer = new MutationObserver(() => {
            if (el.options.length > 1) {
                el.value = String(idEmpresa);
                el.disabled = true;
                el.style.backgroundColor = '#f0f4ff';
                observer.disconnect();
                // Disparar cambio para que se carguen datos filtrados
                el.dispatchEvent(new Event('change'));
            }
        });
        observer.observe(el, { childList: true });
    });
}

// ==========================================
// MOSTRAR NOMBRE Y ROL EN EL HEADER
// ==========================================
function _mostrarUsuario(sesion) {
    const etiquetas = {
        super_admin: 'Super Administrador',
        emp_admin:   'Administrador de Empresa',
        supervisor:  'Supervisor (Solo Lectura)'
    };
    const nombreEl = document.getElementById('display-user-name');
    const rolEl    = document.getElementById('display-user-role');
    const avatarEl = document.querySelector('.top-user-avatar');

    if (nombreEl) nombreEl.textContent = sesion.nombre || 'Usuario';
    if (rolEl)    rolEl.textContent    = etiquetas[sesion.rol] || sesion.rol;
    if (avatarEl) avatarEl.textContent = (sesion.nombre || 'U')
        .split(' ').map(w => w[0]).join('').substring(0, 2).toUpperCase();
}

// ==========================================
// HELPERS PÚBLICOS
// ==========================================
function getSesion() {
    try { return JSON.parse(localStorage.getItem('sesion') || '{}'); }
    catch (e) { return {}; }
}

// Retorna ?empresa=ID si el usuario es emp_admin, para filtrar en fetch
function getParamsEmpresa() {
    const s = getSesion();
    return (s.rol === ROLES.EMP_ADMIN && s.id_empresa) ? `?empresa=${s.id_empresa}` : '';
}

function puedeEditar() {
    const s = getSesion();
    return s.rol === ROLES.SUPER_ADMIN;
}

window.AuthRoles = { inicializarSeguridad, getSesion, getParamsEmpresa, puedeEditar, ROLES };

// Auto-inicializar (excepto en login)
(function () {
    const pagina = window.location.pathname.split('/').pop() || '';
    if (!['login.html', 'recuperacion.html'].includes(pagina.toLowerCase())) {
        inicializarSeguridad();
    }
})();