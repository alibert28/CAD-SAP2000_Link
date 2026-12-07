"""Progreso DETERMINADO del flujo de trabajo, sin animación infinita.

Representa avance de *etapas lógicas*, NO porcentaje de duración/tiempo.
Solo avanza al recibir una etapa documentada o un contador de entidades.
"""
from __future__ import annotations

PLANS = {
    'sw': ('Buscando SOLIDWORKS abierto', 'Leyendo documento activo de SOLIDWORKS'),
    'connect': ('Conectando a la instancia activa de SAP2000', 'Leyendo geometría de Frames SAP2000'),
    'link': ('Extrayendo segmentos del Croquis 3D',
             'Conectando a SAP2000 para crear vínculo',
             'Leyendo geometría de Frames SAP2000',
             'Vinculando líneas y Frames'),
    'compare': ('Verificando vínculo y leyendo SOLIDWORKS',
                'Extrayendo segmentos del Croquis 3D',
                'Conectando al modelo activo de SAP2000',
                'Leyendo geometría de Frames SAP2000',
                'Leyendo perfiles SAP2000',
                'Leyendo liberaciones SAP2000',
                'Leyendo apoyos SAP2000',
                'Preparando inventario completo'),
    'apply': ('Validando archivos y configuración',
              'Extrayendo segmentos del Croquis 3D',
              'Verificando SAP2000 y asignaciones actuales',
              'Comprobando integridad de la revisión',
              'Preparando copia de seguridad',
              'Protegiendo nudos especiales',
              'Moviendo nudos existentes',
              'Creando nudos nuevos',
              'Añadiendo barras nuevas',
              'Eliminando barras confirmadas',
              'Verificando el modelo resultante',
              'Verificando extremos de barras',
              'Guardando revisión final y vinculación'),
    'create': ('Leyendo archivo de origen', 'Ejes:', 'Topología:',
               'DXF auxiliar:', 'SAP2000: modelo nuevo', 'SAP2000: archivo guardado:'),
    'highlight': ('Seleccionando Frames en SAP2000',),
    'open_sw': (), 'open_sdb': (),
    'rebuild_sdb': ('Vínculo validado', 'Reconstruyendo nudos desde el vínculo',
                    'Reconstruyendo Frames sin sección', 'Leyendo geometría de Frames SAP2000',
                    'Sustituyendo SDB solo después de verificar y respaldar'),
    'struct': ('Conectando a SAP2000 para leer propiedades',
               'Leyendo perfiles, liberaciones y cargas de Frames',
               'Leyendo apoyos y cargas de nudos',
               'Guardando inventario estructural'),
    'struct_auto': ('Conectando a SAP2000 para leer propiedades',
                    'Leyendo perfiles, liberaciones y cargas de Frames',
                    'Leyendo apoyos y cargas de nudos',
                    'Guardando inventario estructural'),
    'rebuild_link': ('Leyendo líneas e identificadores de SOLIDWORKS',
                     'Extrayendo segmentos del Croquis 3D', 'Leyendo Frames del SDB abierto',
                     'Leyendo geometría de Frames SAP2000', 'Vinculando líneas y Frames',
                     'Guardando nuevo vínculo tras verificación geométrica'),
}


class LogicalProgress:
    def __init__(self, task):
        self.task = task
        self.phases = PLANS.get(task, ())
        self.last_percent = 0.0
        self.last_step = 0

    def update(self, phase: str, done=None, total=None):
        """Retorna porcentaje de etapas (0..99), etapa ordinal y recuento real.

        Un evento desconocido o una espera COM conserva el nivel previo;
        nunca simula actividad ni inventa progreso.
        """
        match = None
        for index, prefix in enumerate(self.phases):
            if str(phase).casefold().startswith(prefix.casefold()):
                match = index
                break
        if match is not None:
            valid = (isinstance(done, int) and not isinstance(done, bool) and
                     isinstance(total, int) and not isinstance(total, bool) and
                     total > 0 and 0 <= done <= total)
            fraction = done / total if valid else 0.0
            computed = 100.0 * (match + fraction) / len(self.phases)
            self.last_percent = max(self.last_percent, min(computed, 99.0))
            self.last_step = max(self.last_step, match + 1)
        return self.last_percent, self.last_step, len(self.phases)
