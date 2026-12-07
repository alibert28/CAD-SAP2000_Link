"""Ajuste opcional y estricto de la rejilla GLOBAL mediante tablas CSI.

Se conservan los identificadores/número de ejes. Las ordenadas se trasladan
(o escalan) para abarcar los extremos de los nudos Frame. Nunca crea, divide,
o fusiona elementos estructurales. Cualquier incompatibilidad detiene la
operación, que debe ejecutarse sobre una revisión con respaldo.
"""
from __future__ import annotations

import math
from collections import defaultdict


class GridCompatibilityError(RuntimeError):
    pass


def _canon(value):
    return ''.join(c.lower() for c in str(value) if c.isalnum())


def _column(fields, names):
    aliases={_canon(x) for x in names}
    matches=[i for i, f in enumerate(fields) if _canon(f) in aliases]
    if len(matches)!=1:
        raise GridCompatibilityError('La tabla Grid no tiene una columna única compatible: '+', '.join(names))
    return matches[0]


def _result(raw):
    # Forma usual de pywin32/comtypes: (TableVersion, FieldsKeysIncluded,
    # NumberRecords, TableData, ret). No interpretamos respuestas inciertas.
    if not isinstance(raw, (tuple, list)) or len(raw)!=5:
        raise GridCompatibilityError('SAP2000 devolvió un formato no reconocido para la tabla Grid.')
    version, fields, number, flat, ret=raw
    if ret!=0 or not isinstance(number,int) or number<1:
        raise GridCompatibilityError('No se puede leer la tabla Grid (retorno '+str(ret)+').')
    fields=list(fields)
    flat=list(flat)
    if not fields or len(flat)!=number*len(fields):
        raise GridCompatibilityError('Datos Grid incompletos; no se modificará el modelo.')
    return version,fields,[flat[i:i+len(fields)] for i in range(0,len(flat),len(fields))]


def remap_grid(rows, fields, points):
    """Devuelve una copia de filas con nuevas ordenadas; los demás campos intactos.

    Únicamente la rejilla GLOBAL cartesiana. Se preservan órdenes relativos,
    nombres y cantidad de líneas. Para geometría plana se desplaza la
    rejilla en ese eje sin colapsar varias líneas en una sola.
    """
    if not points:
        raise GridCompatibilityError('No hay nudos estructurales con los que ajustar la Grid.')
    bounds={axis:(min(p[idx] for p in points.values()),max(p[idx] for p in points.values()))
            for idx,axis in enumerate('XYZ')}
    for pair in bounds.values():
        if not all(math.isfinite(v) for v in pair):
            raise GridCompatibilityError('Coordenadas no finitas al calcular la envolvente.')
    sys_i=_column(fields,('CoordSys','CoordSystem','CoordinateSystem','Name','GridSys'))
    axis_i=_column(fields,('AxisDir','GridDirection','Direction','GridDir'))
    coord_i=_column(fields,('XRYZCoord','Ordinate','Coordinate','GridOrdinate'))
    grouped=defaultdict(list)
    new_rows=[list(row) for row in rows]
    for idx,row in enumerate(new_rows):
        if str(row[sys_i]).strip().upper()!='GLOBAL':
            continue
        axis_label=str(row[axis_i]).strip().upper()
        axis=axis_label[0] if axis_label else ''
        if not axis or axis not in ('X','Y','Z') or not (axis_label==axis or axis_label.startswith(axis+' (')):
            continue
        try:
            val=float(str(row[coord_i]).replace(',','.'))
        except ValueError as exc:
            raise GridCompatibilityError('Ordenada Grid no numérica en el eje '+axis) from exc
        if not math.isfinite(val):
            raise GridCompatibilityError('Ordenada Grid no finita en el eje '+axis)
        grouped[axis].append((idx,val))
    if not grouped:
        raise GridCompatibilityError('No se localizaron líneas cartesianas GLOBAL editables en SAP2000.')
    changes=0
    for axis, entries in grouped.items():
        old_values=[x[1] for x in entries]
        old_min,old_max=min(old_values),max(old_values)
        lo,hi=bounds[axis]
        for rowidx,old in entries:
            if abs(hi-lo)<1e-9:
                # Modelo plano: conserva el espaciamiento que el usuario definió.
                new=old+(lo-(old_min+old_max)/2)
            elif abs(old_max-old_min)<1e-9:
                # Una sola ordenada no puede abarcar dos límites; colocarla
                # en el mínimo y dejar constancia en la documentación.
                new=lo
            else:
                new=lo+(old-old_min)*(hi-lo)/(old_max-old_min)
            if abs(new-old)>1e-9:
                changes+=1
            new_rows[rowidx][coord_i]=format(new,'.12g')
    return new_rows,changes,sorted(grouped),bounds


def update_global_grid(model, points, log=print):
    """Aplicar y verificar Grid. Debe llamarse después de crear una revisión SDB.

    La rutina superior verifica nuevamente la geometría de los Frames y
    revierte al respaldo si SAP2000 mueve nudos por 'Glue to Grid Lines'.
    """
    try:
        db=model.DatabaseTables
    except Exception as exc:
        raise GridCompatibilityError('Esta versión de SAP2000 no expone DatabaseTables.') from exc
    errors=[]
    for key in ('Grid Definitions - Grid Lines','Grid Lines'):
        try:
            try:
                raw=db.GetTableForEditingArray(key,'')
            except TypeError:
                raw=db.GetTableForEditingArray(key)
            version,fields,rows=_result(raw)
            revised,changes,axes,bounds=remap_grid(rows,fields,points)
        except Exception as exc:
            errors.append(f'{key}: {exc}')
            continue
        if changes==0:
            log('La Grid GLOBAL ya coincide en sus ordenadas; sin cambios.')
            return {'changed':0,'axes':axes,'key':key}
        flattened=[str(cell) if cell is not None else '' for row in revised for cell in row]
        try:
            # No aceptar una respuesta desconocida como éxito.
            ret=db.SetTableForEditingArray(key,version,fields,len(revised),flattened)
            if isinstance(ret,(tuple,list)):
                ret=ret[-1]
            if ret!=0:
                raise GridCompatibilityError('SetTableForEditingArray devolvió '+str(ret))
            result=db.ApplyEditedTables(True)
            if not isinstance(result,(tuple,list)) or len(result)<6:
                raise GridCompatibilityError('ApplyEditedTables devolvió un resultado no comprobable.')
            # Los envoltorios COM pueden devolver ret al principio o al final.
            if isinstance(result[-1], (int, float)):
                ret_code=int(result[-1]); fatal=int(result[0]); errors_count=int(result[1])
            elif isinstance(result[0], (int, float)):
                ret_code=int(result[0]); fatal=int(result[1]); errors_count=int(result[2])
            else:
                raise GridCompatibilityError('Firma de ApplyEditedTables no reconocida.')
            if ret_code!=0 or fatal or errors_count:
                raise GridCompatibilityError('SAP2000 rechazó Grid: '+str(result))
        except Exception as exc:
            try: db.CancelTableEditing()
            except Exception: pass
            raise GridCompatibilityError('No fue posible aplicar Grid GLOBAL de manera segura: '+str(exc)) from exc
        # Leer de vuelta las filas para evitar un falso positivo.
        try:
            try: verify=db.GetTableForEditingArray(key,'')
            except TypeError: verify=db.GetTableForEditingArray(key)
            _,check_fields,check_rows=_result(verify)
            cidx=_column(check_fields,('XRYZCoord','Ordinate','Coordinate','GridOrdinate'))
            if len(check_rows)!=len(revised):
                raise GridCompatibilityError('La cantidad de líneas Grid cambió inesperadamente.')
            expected_coord=_column(fields,('XRYZCoord','Ordinate','Coordinate','GridOrdinate'))
            for a,b in zip(revised,check_rows):
                if abs(float(a[expected_coord])-float(b[cidx]))>1e-6:
                    raise GridCompatibilityError('SAP2000 no conservó las nuevas ordenadas Grid.')
        except Exception as exc:
            raise GridCompatibilityError('Grid aplicada pero no verificada; se requiere recuperar el respaldo: '+str(exc)) from exc
        log(f'Grid GLOBAL ajustada: {changes} ordenadas modificadas en ejes {", ".join(axes)}.')
        return {'changed':changes,'axes':axes,'key':key}
    raise GridCompatibilityError('Ninguna tabla editable de rejilla GLOBAL fue reconocida. '+ ' | '.join(errors))
