"""CAD–SAP Link | Espacio de trabajo unificado y ejes inmutables por vínculo."""
from __future__ import annotations

import json
import math
import os
import queue
import sys
import threading
import time
import traceback
from pathlib import Path

from sw_sap_link import project_files as pf
from sw_sap_link import file_associations as associations
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk, filedialog, messagebox, simpledialog

import sw_sap_link.SW.conversor_croquis3d_sap2000 as core
import sw_sap_link.SAP2000.adapter as sync
import sw_sap_link.SAP2000.sap_vivo as live
import sw_sap_link.config.link_options as saved_options
import sw_sap_link.sync.identity as ids
import sw_sap_link.sync.recovery as recovery
from sw_sap_link.gui.avance import LogicalProgress
from sw_sap_link.gui import status as ps
from sw_sap_link.gui import ui_state as ux
from sw_sap_link.SAP2000 import profile_history as ph
from sw_sap_link.SAP2000 import estructura_snapshot as structural
from sw_sap_link.SAP2000 import frame_visual as fv

CONFIG = Path(os.getenv('APPDATA', str(Path.home()))) / 'SW_SAP_Link' / 'config.json'


class Window:
    def __init__(self, root):
        self.root=root
        root.title('CAD–SAP Link · Sincronización geométrica')
        root.minsize(820,620)
        self._center_window(root,1020,730)
        self.queue=queue.Queue(); self.busy=False; self.preview=None
        self._comparison_action=None  # verify or sync, never implicitly mutate on verify
        self.started_at=None; self.progress_last_phase=''
        self.progress_meter=LogicalProgress('compare'); self.running_source_stamp=None
        self.running_input_signature=None; self.running_sdb_stamp=None
        self.remaps={}; self.old_options={}; self.new_options={}
        self.source=tk.StringVar(); self.sdb=tk.StringVar()
        self.tol=tk.StringVar(value='0.01'); self.omit=tk.BooleanVar(value=True)
        self.axis_mode=tk.StringVar(value=core.AXIS_SW)
        self.axis_x=tk.StringVar(value='-Z'); self.axis_y=tk.StringVar(value='-X'); self.axis_z=tk.StringVar(value='Y')
        self.auto_watch=tk.BooleanVar(value=True); self.last_source=''; self.last_stamp=None
        self.last_sdb_path=''; self.last_sdb_stamp=None
        # No confundir "sin cambios pendientes" con una tabla sin datos.
        # Después de una sincronización se activa para ver el modelo actualizado.
        self.show_all=tk.BooleanVar(value=False)
        self.adjust_grid=tk.BooleanVar(value=True)  # opción explícita; se aplica solo al sincronizar
        self.only_changes=tk.BooleanVar(value=True)
        self.allow_recreate=tk.BooleanVar(value=False)
        self._autosize_job=None
        self._tip_job=None
        self._tip_window=None
        self._tip_target=None
        self.advanced_details=tk.BooleanVar(value=False)
        self.sw_status=tk.StringVar(value='Selecciona la pieza o detecta SOLIDWORKS abierto')
        self.sap_status=tk.StringVar(value='Se abrirá el SDB seleccionado en una sesión privada al comparar')
        self.summary=tk.StringVar(value='Sin resultados. Ejecuta Verificar para comparar.')
        self.progress_label=tk.StringVar(value='En espera')
        self.sync_hint=tk.StringVar(value='En espera')
        self.structural_view=tk.StringVar(value='Sin consultar · Pulsa «Leer modelo SAP2000» para leer perfiles, cargas y apoyos.')
        self.structural_view_path=None
        self.old_choice=tk.StringVar(); self.new_choice=tk.StringVar()
        self.verified=None
        self.source_changed=False
        self.sdb_changed=False
        self.dashboard=None
        self.banner_mode='current'
        self.project_name=tk.StringVar(value='1. Selecciona el archivo CAD')
        self.technical_status=tk.StringVar(value='Los archivos auxiliares se gestionan automáticamente.')
        self.project_state=tk.StringVar(value='Selecciona el archivo CAD para comenzar.')
        self.activity_status=tk.StringVar(value='Selecciona un archivo .SLDPRT.')
        self.action_hint=tk.StringVar(value='Selecciona un archivo CAD.')
        self._button_reasons={}
        self._default_action_hint=''
        self._hovered_action=None
        self.source_card=tk.StringVar(value='Sin archivo')
        self.link_card=tk.StringVar(value='No creado')
        self.struct_card=tk.StringVar(value='No creado')
        self.sap_card=tk.StringVar(value='Sin archivo')
        self.source_detail=tk.StringVar(value='Archivo .SLDPRT pendiente')
        self.link_detail=tk.StringVar(value='Se crea al vincular el modelo')
        self.struct_detail=tk.StringVar(value='Se crea al leer SAP2000')
        self.sap_detail=tk.StringVar(value='Archivo .SDB pendiente')
        self.arrow_sw=tk.StringVar(value='⇄\nSIN VERIFICAR')
        self.arrow_link=tk.StringVar(value='⇄\nSIN VERIFICAR')
        self.arrow_struct=tk.StringVar(value='⇄\nSIN VERIFICAR')
        self._load_config()
        self._ui()
        for v in (self.tol,self.omit,self.axis_mode,self.axis_x,self.axis_y,self.axis_z):
            v.trace_add('write',self._clear_preview)
        for v in (self.source,self.sdb):
            v.trace_add('write',self._file_changed)
        for v in (self.axis_mode,self.axis_x,self.axis_y,self.axis_z):
            v.trace_add('write',self._axis_update)
        self._axis_update()
        self._refresh_axis_lock()
        self._poll_job=root.after(130,self._poll)
        self._watch_job=root.after(1800,self._watch)
        root.bind('<Destroy>', self._on_window_destroyed, add='+')
        root.protocol('WM_DELETE_WINDOW',self._close)
        self._buttons()
        self._update_table_columns()
        self._refresh_link_button()
        self._refresh_axis_lock()
        self._refresh_dashboard()
        self.log('Sincronizador iniciado: flujo CAD → SDB sin gestor de proyectos.')

    @staticmethod
    def _center_window(root, width, height):
        """Ubica la ventana inicial en el centro del área visible de pantalla."""
        screen_width=root.winfo_screenwidth()
        screen_height=root.winfo_screenheight()
        width=min(width,screen_width)
        height=min(height,screen_height)
        x=max(0,(screen_width-width)//2)
        y=max(0,(screen_height-height)//2)
        root.geometry(f'{width}x{height}+{x}+{y}')

    def _ui(self):
        """Una ventana con navegación consistente por pestañas generales."""
        style=ttk.Style(self.root)
        try: style.theme_use('vista' if sys.platform=='win32' else 'clam')
        except tk.TclError: pass
        style.configure('Head.TLabel',font=('Segoe UI',16,'bold'))
        style.configure('Muted.TLabel',foreground='#586779')
        style.configure('Main.TButton',font=('Segoe UI',10,'bold'),padding=(14,8))
        style.configure('Secondary.TButton',font=('Segoe UI',10),padding=(14,8))
        style.configure('Destructive.TButton',font=('Segoe UI',10,'bold'),
                        foreground='#9C2626',padding=(14,8))
        frame=ttk.Frame(self.root,padding=14)
        frame.pack(fill='both',expand=True)

        # Cabecera: solo crear/abrir y un menú de funciones no cotidianas.
        head=ttk.Frame(frame)
        head.pack(fill='x',pady=(0,14))
        brand=ttk.Frame(head)
        brand.pack(side='left',fill='x',expand=True)
        ttk.Label(brand,text='CAD–SAP Link',style='Head.TLabel').pack(anchor='w')
        ttk.Label(brand,text='Sincronización geométrica',
                  style='Muted.TLabel').pack(anchor='w')
        # Tamaño fijo: los cambios de estado nunca deben redimensionar la cabecera
        # ni desplazar las pestañas. El texto se ajusta dentro de la tarjeta.
        self.status_card=tk.Frame(head,width=350,height=108,bg='#F7F9FC',
                                  highlightbackground='#D7DDE5',highlightthickness=1)
        self.status_card.pack(side='right',anchor='ne',padx=(12,0))
        self.status_card.pack_propagate(False)
        tk.Label(self.status_card,text='Estado',bg='#F7F9FC',fg='#64748B',
                 font=('Segoe UI',9,'bold'),anchor='w').place(x=10,y=6,width=328,height=18)
        tk.Label(self.status_card,textvariable=self.project_state,bg='#F7F9FC',fg='#0F172A',
                 font=('Segoe UI',10,'bold'),anchor='w',justify='left',
                 wraplength=216).place(x=10,y=29,width=216,height=37)
        self.sync_banner=tk.Label(self.status_card,textvariable=self.sync_hint,
                                  bg='#E2E8F0',fg='#334155',anchor='center',justify='center',
                                  padx=4,font=('Segoe UI',8,'bold'))
        self.sync_banner.place(x=231,y=34,width=106,height=24)
        self.status_detail=tk.Label(self.status_card,textvariable=self.activity_status,
                                    bg='#F7F9FC',fg='#586779',font=('Segoe UI',9),
                                    anchor='nw',justify='left',wraplength=326)
        self.status_detail.place(x=10,y=66,width=328,height=39)
        # Las pestañas son generales: cada una ocupa todo el espacio de trabajo
        # disponible debajo de la cabecera y controla su propio contenido.
        self.arrow_widgets={}
        self.connection_visible=True
        self.connection_controls=[]
        # Reservar el espacio inferior antes de colocar el Notebook expansible.
        # Si se empaqueta al final, las tablas pueden consumir toda la altura y
        # ocultar el progreso incluso cuando la aplicación está en reposo.
        progress_box=ttk.Frame(frame)
        progress_box.pack(side='bottom',fill='x',pady=(8,0))
        self.progress_bar=ttk.Progressbar(progress_box,mode='determinate',maximum=100,value=0)
        self.progress_bar.pack(fill='x',pady=(0,5))
        ttk.Label(progress_box,textvariable=self.progress_label,style='Muted.TLabel').pack(anchor='w')
        self.main_tabs=ttk.Notebook(frame)
        self.main_tabs.pack(fill='both',expand=True)
        self.sync_page=ttk.Frame(self.main_tabs,padding=(10,12))
        self.struct_page=ttk.Frame(self.main_tabs,padding=(10,12))
        self.settings_page=ttk.Frame(self.main_tabs,padding=(10,12))
        self.utilities_page=ttk.Frame(self.main_tabs,padding=(10,12))
        self.main_tabs.add(self.sync_page,text='Sincronización')
        self.main_tabs.add(self.struct_page,text='Modelo SAP2000')
        self.main_tabs.add(self.settings_page,text='Configuración')
        self.main_tabs.add(self.utilities_page,text='Herramientas')
        self.main_tabs.select(self.sync_page)

        self.sync_workspace=ttk.Frame(self.sync_page)
        self.sync_workspace.pack(fill='both',expand=True)
        # Los nombres completos ya se muestran en los campos: evitar duplicarlos.

        # Rutas visibles dentro de cada pestaña general; el usuario no cambia de contexto
        # para revisar o sincronizar el mismo par CAD–SDB.
        connection=ttk.LabelFrame(self.sync_workspace,text='Archivos',padding=10)
        self.connection_details=connection
        self._path_row(connection,'SOLIDWORKS',self.source,self._browse_sw,
                       'Detectar activa',self._detect_sw,open_command=self._open_sw)
        self._path_row(connection,'SAP2000',self.sdb,self._browse_sdb,
                       'Conectar abierto',self._connect,open_command=self._open_sdb)
        self.recreate_line=ttk.Frame(connection)
        self.recreate_line.pack(fill='x',pady=(4,3))
        self.recreate_check=ttk.Checkbutton(
            self.recreate_line, text='Permitir recrear el SDB existente',
            variable=self.allow_recreate, command=self._buttons)
        self.recreate_check.pack(side='left',padx=(84,8))
        self.sdb_path_hint=tk.StringVar(value='')
        self.sdb_path_hint_widget=ttk.Label(connection,textvariable=self.sdb_path_hint,
                                            style='Muted.TLabel')
        self.sdb_path_hint_widget.pack(fill='x',anchor='w',padx=(84,0))
        axis_line=ttk.Frame(connection)
        axis_line.pack(fill='x',pady=(7,0))
        self.axis_summary=tk.StringVar(value='Ejes CAD → SAP2000: −Z, −X, Y')
        ttk.Label(axis_line,textvariable=self.axis_summary,style='Muted.TLabel').pack(side='left')
        self.axis_lock_labels=[]
        connection.pack(fill='x',pady=(0,10))

        self.struct_workspace=ttk.Frame(self.struct_page)
        self.struct_workspace.pack(fill='both',expand=True)
        # La selección CAD/SDB es única y reside en «Sincronización».
        # «Modelo SAP2000» consume las mismas StringVar sin duplicar entradas.
        model_source=ttk.Frame(self.struct_workspace)
        model_source.pack(fill='x',pady=(0,10))
        ttk.Label(model_source,text='Modelo SAP2000:',font=('Segoe UI',10,'bold')).pack(side='left')
        ttk.Label(model_source,textvariable=self.sdb,style='Muted.TLabel').pack(
            side='left',fill='x',expand=True,padx=(8,0))

        top_cards=ttk.Frame(self.sync_workspace)
        self.actions_frame=top_cards
        top_cards.pack(fill='x',pady=(0,10))
        # Las cuatro acciones visibles ocupan una única fila, con celdas de igual ancho.
        # La tarjeta dispone de todo el ancho para conservar las etiquetas completas.
        top_cards.columnconfigure(0,weight=1)
        actions_card=ttk.LabelFrame(top_cards,text='Acciones',padding=(12,10))
        actions_card.grid(row=0,column=0,sticky='ew')
        bar=ttk.Frame(actions_card)
        bar.pack(fill='x')
        for column in range(4):
            bar.columnconfigure(column,weight=1,uniform='sync_actions')
        self.b_verify=ttk.Button(bar,text='Verificar',command=self._verify_start,
                                 style='Main.TButton')
        self.b_compare=ttk.Button(bar,text='Sincronizar',command=self._sync_start,
                                  style='Main.TButton')
        self.b_apply=ttk.Button(bar,text='Aplicar cambios',
                                command=self._apply,style='Main.TButton')
        self.b_link=ttk.Button(bar,text='Crear vínculo',command=self._link,
                               style='Secondary.TButton')
        self.b_init=ttk.Button(bar,text='Crear SDB inicial',command=self._create_or_recreate,
                               style='Secondary.TButton')
        for column, button in enumerate((self.b_verify,self.b_compare,self.b_init,self.b_link)):
            button.grid(row=0,column=column,sticky='ew',padx=(0,8) if column < 3 else (0,0))
        self.action_help=tk.Label(actions_card,textvariable=self.action_hint,
                                  font=('Segoe UI',9),fg='#536376',
                                  anchor='w',justify='left',height=1)
        self.action_help.pack(fill='x',pady=(8,0))
        for key, button in (('verify',self.b_verify),('sync',self.b_compare),
                            ('create',self.b_init),('link',self.b_link)):
            button.bind('<Enter>',lambda event, action=key: self._show_action_help(action))
            button.bind('<Leave>',lambda event: self._show_action_help(None))
            button.bind('<FocusIn>',lambda event, action=key: self._show_action_help(action))
            button.bind('<FocusOut>',lambda event: self._show_action_help(None))

        model_actions=ttk.Frame(self.struct_workspace)
        model_actions.pack(fill='x',pady=(0,8))
        self.b_struct_main=ttk.Button(model_actions,text='Leer modelo',command=self._save_structure,
                                      style='Main.TButton')
        self.b_struct_main.pack(side='left')
        self.b_recover_cad=ttk.Button(bar,text='Recuperar CAD anterior',command=self._recover_cad)

        # El estado principal se presenta en la tarjeta superior derecha.
        # Las propiedades se presentan únicamente en «Modelo SAP2000».

        # Las opciones y herramientas están embebidas en la ÚNICA ventana principal.
        # Configuración es una pestaña general; las acciones raras están agrupadas
        # en Herramientas sin crear ninguna ventana Toplevel adicional.
        self.tabs=ttk.Notebook(self.utilities_page)
        self.tabs.pack(fill='both',expand=True)
        advanced=ttk.Frame(self.tabs,padding=12)
        options=self.settings_page
        recovery_tab=ttk.Frame(self.tabs,padding=12)
        diagnostics=ttk.Frame(self.tabs,padding=12)
        self.extra_pages={'Opciones': options}
        for name,page in [('Identificadores',advanced),('Recuperación',recovery_tab),('Registro',diagnostics)]:
            self.tabs.add(page,text=name)
            self.extra_pages[name]=page
        self.extra_pages['Herramientas']=recovery_tab

        view=ttk.LabelFrame(self.struct_workspace,text='Propiedades del modelo',padding=9)
        self.view_frame=view
        view.pack(fill='both',expand=True,pady=(0,8))
        # Resumen del SDB solo en su pestaña: nunca duplicar datos estructurales en Sincronización.
        ttk.Label(view,textvariable=self.structural_view,wraplength=930).pack(anchor='w',fill='x',pady=(0,8))
        self.model_tabs=ttk.Notebook(view)
        self.model_tabs.pack(fill='both',expand=True)
        self.frames_page=ttk.Frame(self.model_tabs,padding=4)
        self.points_page=ttk.Frame(self.model_tabs,padding=4)
        self.model_tabs.add(self.frames_page,text='Barras')
        self.model_tabs.add(self.points_page,text='Nodos')
        self.model_tabs.select(self.frames_page)
        self._create_structure_table(self.frames_page,'frames_table',('Frame','Perfil','Cargas puntuales','Cargas distribuidas'))
        self._create_structure_table(self.points_page,'points_table',('Nodo','Apoyo','Cargas nodales','Desplazamientos'))
        self.model_notice=tk.StringVar(value='Sin consultar · Pulsa «Leer modelo SAP2000» para mostrar las propiedades vigentes.')
        ttk.Label(view,textvariable=self.model_notice,style='Muted.TLabel').pack(anchor='w',pady=(5,0))

        self.changes_view=ttk.LabelFrame(self.sync_workspace,text='Cambios geométricos',padding=9)
        self.changes_view.pack(fill='both',expand=True,pady=(0,8))
        self.changes_page=ttk.Frame(self.changes_view,padding=4)
        self.changes_page.pack(fill='both',expand=True)
        self.all_columns=('sw','sap','type','before','after','profile','profile_state',
                          'axes','cp','mirror2','mirror3','stiffness','offsets')
        self.basic_columns=('sw','sap','type','before','after','profile','profile_state')
        self.advanced_columns=('axes','cp','mirror2','mirror3','stiffness','offsets')
        # Ancho mínimo y máximo para evitar celdas demasiado grandes.
        self.column_settings={
            'sw':('Línea / ID SW',125,300), 'sap':('Frame SAP',85,130),
            'type':('Operación',105,170), 'before':('Largo anterior',110,145),
            'after':('Largo nuevo',105,145), 'profile':('Perfil actual',115,320),
            'profile_state':('Estado perfil',105,165),
            'axes':('Ejes locales',105,150), 'cp':('CP ⓘ',65,95),
            'mirror2':('Espejo 2',85,115), 'mirror3':('Espejo 3',85,115),
            'stiffness':('Rigidez transf.',105,150), 'offsets':('Offsets I/J',130,335),
        }
        preview_tools=ttk.Frame(self.changes_page)
        preview_tools.pack(fill='x',pady=(0,4))
        ttk.Checkbutton(preview_tools,text='Más columnas',variable=self.advanced_details,
                        command=self._toggle_advanced_details).pack(side='left',padx=(0,18))
        ttk.Checkbutton(preview_tools,text='Solo cambios',variable=self.only_changes,
                        command=self._toggle_only_changes).pack(side='left')
        self.b_highlight=ttk.Button(preview_tools,text='Resaltar en SAP2000',command=self._highlight)
        self.b_highlight.pack(side='right')
        table_area=ttk.Frame(self.changes_page);table_area.pack(fill='both',expand=True)
        self.table=ttk.Treeview(table_area,columns=self.all_columns,show='headings',height=9,selectmode='extended')
        for col,(label,min_width,max_width) in self.column_settings.items():
            self.table.heading(col,text=label)
            self.table.column(col,width=min_width,minwidth=min_width,stretch=False,anchor='w')
        self.table.configure(xscrollcommand=lambda *args: hscroll.set(*args))
        hscroll=ttk.Scrollbar(table_area,orient='horizontal',command=self.table.xview)
        vscroll=ttk.Scrollbar(table_area,orient='vertical',command=self.table.yview)
        self.table.configure(yscrollcommand=vscroll.set)
        self.table.grid(row=0,column=0,sticky='nsew')
        vscroll.grid(row=0,column=1,sticky='ns')
        hscroll.grid(row=1,column=0,sticky='ew')
        table_area.columnconfigure(0,weight=1);table_area.rowconfigure(0,weight=1)
        # Colores discretos + estado textual: accesibles incluso sin distinguir colores.
        self.table.tag_configure('unchanged',background='#F2F5F8',foreground='#374151')
        self.table.tag_configure('modified', background='#FFF1CB',foreground='#795300')
        self.table.tag_configure('added',background='#DCF5E8',foreground='#14693B')
        self.table.tag_configure('removed',background='#FDE1E1',foreground='#8F2424')
        self.table.tag_configure('profile_changed',background='#DCEBFF',foreground='#20518A')
        ttk.Label(self.changes_page,textvariable=self.summary,wraplength=900,style='Muted.TLabel').pack(anchor='w',pady=(8,0))

        match=ttk.LabelFrame(advanced,text='Reasociar un segmento recreado en SOLIDWORKS',padding=12)
        match.pack(fill='both',expand=True)
        ttk.Label(match,text='Usa esta opción solo cuando una línea nueva representa exactamente la misma barra que una '
                  'línea antigua. Sin reasociar, el sistema propondrá una baja y un alta separadas.',
                  wraplength=850).pack(anchor='w',pady=(0,12))
        ttk.Label(match,text='Línea anterior / Frame SAP:').pack(anchor='w')
        self.old_combo=ttk.Combobox(match,textvariable=self.old_choice,state='readonly',width=85)
        self.old_combo.pack(anchor='w',fill='x',pady=5)
        ttk.Label(match,text='Línea nueva de SOLIDWORKS:').pack(anchor='w')
        self.new_combo=ttk.Combobox(match,textvariable=self.new_choice,state='readonly',width=85)
        self.new_combo.pack(anchor='w',fill='x',pady=5)
        ttk.Button(match,text='Confirmar identidad y comparar nuevamente',command=self._remap).pack(anchor='w',pady=12)
        self.remap_text=tk.Text(match,height=9,width=90,state='disabled',wrap='word')
        self.remap_text.pack(fill='both',expand=True)
        ttk.Button(match,text='Quitar todas las reasociaciones',command=self._clear_remaps).pack(anchor='e',pady=9)

        self.b_restore=ttk.Button(options,text='Restaurar configuración guardada en .cadlink.json',command=self._restore_link_options)
        self.b_restore.pack(anchor='w',pady=(0,10))
        ttk.Checkbutton(options,text='Adaptar Grid GLOBAL a la envolvente de los Frames al actualizar SAP2000',
                        variable=self.adjust_grid).pack(anchor='w',pady=(0,10))
        config=ttk.LabelFrame(options,text='Coordenadas y lectura de croquis',padding=12)
        config.pack(fill='x')
        ttk.Label(config,text='Modo de ejes:').grid(row=0,column=0,sticky='w',pady=6)
        self.axis_mode_box=ttk.Combobox(config,textvariable=self.axis_mode,state='readonly',width=38,
                     values=(core.AXIS_SW,core.AXIS_KEEP,core.AXIS_CUSTOM))
        self.axis_mode_box.grid(row=0,column=1,sticky='w')
        self.axis_lock_notice=ttk.Label(config,text='Los ejes se fijan al crear el SDB. Para otra orientación, recrea el modelo desde CAD.',
                  style='Muted.TLabel',wraplength=660)
        self.axis_lock_notice.grid(row=8,column=0,columnspan=2,sticky='w',pady=(6,0))
        self.axis_boxes=[]
        for row,(label,var) in enumerate((('X SAP',self.axis_x),('Y SAP',self.axis_y),('Z SAP',self.axis_z)),start=1):
            ttk.Label(config,text=label).grid(row=row,column=0,sticky='w',pady=3)
            box=ttk.Combobox(config,textvariable=var,state='disabled',width=12,values=core.AXIS_CHOICES)
            box.grid(row=row,column=1,sticky='w');self.axis_boxes.append(box)
        ttk.Label(config,text='Tolerancia de nudos (mm):').grid(row=4,column=0,sticky='w',pady=8)
        ttk.Entry(config,textvariable=self.tol,width=14).grid(row=4,column=1,sticky='w')
        ttk.Checkbutton(config,text='Omitir líneas de construcción de SOLIDWORKS',variable=self.omit).grid(
            row=5,column=0,columnspan=2,sticky='w',pady=4)
        ttk.Checkbutton(config,text='Detectar guardados del SLDPRT (no sincroniza automáticamente)',
                        variable=self.auto_watch).grid(row=6,column=0,columnspan=2,sticky='w',pady=4)
        ttk.Label(config,text='Ejes predeterminados: (−Z, −X, Y). No se dividen Frames en cruces interiores.',
                  style='Muted.TLabel').grid(row=7,column=0,columnspan=2,sticky='w',pady=10)

        quick=ttk.LabelFrame(recovery_tab,text='Operaciones sobre el modelo',padding=12)
        quick.pack(fill='x',pady=(0,12))
        ttk.Label(quick,text='Estas acciones pueden sustituir archivos. Se mantienen los respaldos y las confirmaciones de seguridad.',
                  wraplength=790).pack(anchor='w',pady=(0,8))
        ttk.Button(quick,text='Recrear SDB desde CAD…',command=self._recreate_from_cad).pack(side='left',padx=(0,8))
        ttk.Button(quick,text='Deshacer última sincronización SDB…',command=self._undo_sdb).pack(side='left',padx=(0,8))
        ttk.Button(quick,text='Recuperar CAD anterior…',command=self._recover_cad).pack(side='left')

        rec=ttk.LabelFrame(recovery_tab,text='Recuperación de archivos · operaciones avanzadas',padding=14)
        rec.pack(fill='x',pady=(0,12))
        ttk.Label(rec,text='Estas funciones NO sincronizan; reconstruyen archivos bajo demanda. '
                  'Confirma siempre que seleccionaste los archivos correctos.',
                  wraplength=940).pack(anchor='w',pady=(0,13))
        ttk.Label(rec,text='1 · Reconstruir el SDB a partir de su .cadlink.json',
                  font=('Segoe UI',11,'bold')).pack(anchor='w')
        ttk.Label(rec,text='Se recuperan únicamente nombres, nudos, Frames y coordenadas de la última vinculación. '
                  'El JSON NO contiene perfiles, apoyos, liberaciones ni cargas: TODOS los Frames nuevos tendrán sección None. '
                  'Cierra el SDB en SAP2000 antes de continuar. Se conserva una copia de seguridad.',
                  wraplength=940).pack(anchor='w',pady=(3,9))
        self.b_rebuild_sdb=ttk.Button(rec,text='Recrear SDB desde .cadlink.json…',command=self._rebuild_sdb)
        self.b_rebuild_sdb.pack(anchor='w',pady=(0,16))
        ttk.Separator(rec,orient='horizontal').pack(fill='x',pady=(0,14))
        ttk.Label(rec,text='2 · Reconstruir el .cadlink.json desde SOLIDWORKS + SAP2000',
                  font=('Segoe UI',11,'bold')).pack(anchor='w')
        ttk.Label(rec,text='Lee los croquis 2D/3D y los Frames del SDB abierto, y exige coincidencia geométrica '
                  'uno a uno. Si hay ambigüedad se detiene. No modifica el SDB ni sus propiedades. '
                  'Guarda el modelo en SAP2000 antes de comenzar.',
                  wraplength=940).pack(anchor='w',pady=(3,9))
        self.b_rebuild_link=ttk.Button(rec,text='Recrear vínculo desde SLDPRT + SDB…',command=self._rebuild_link)
        self.b_rebuild_link.pack(anchor='w',pady=(0,5))
        ttk.Separator(rec,orient='horizontal').pack(fill='x',pady=(17,14))
        ttk.Label(rec,text='3 · Guardar propiedades estructurales en archivo independiente',
                  font=('Segoe UI',11,'bold')).pack(anchor='w')
        ttk.Label(rec,text='Exporta perfiles, referencias de materiales, liberaciones, apoyos '
                  'y cargas que SAP2000 permita leer. Crea el archivo .structdata.json '
                  'sin alterar el .cadlink.json ni el SDB. Esta exportación puede '
                  'ser parcial y NO reconstruye un modelo completo.',
                  wraplength=940).pack(anchor='w',pady=(3,8))
        self.b_struct=ttk.Button(rec,text='Guardar propiedades de SAP2000…',command=self._save_structure)
        self.b_struct.pack(anchor='w',pady=(0,6))

        pane=ttk.Frame(diagnostics);pane.pack(fill='both',expand=True)
        self.console=tk.Text(pane,font=('Consolas',9),wrap='word',bg='#132332',fg='#E4EDF6')
        self.console.pack(side='left',fill='both',expand=True)
        sb=ttk.Scrollbar(pane,orient='vertical',command=self.console.yview)
        sb.pack(side='right',fill='y');self.console.configure(yscrollcommand=sb.set)
        ttk.Button(diagnostics,text='Copiar registro',command=self._copy_log).pack(anchor='e',pady=6)

    def _project_card(self, parent, row, column, rowspan, label, file_var, detail_var):
        """Estado accesible en dos líneas; no se asume sincronía por existencia."""
        card=tk.Frame(parent,bg='#F5F7FA',highlightbackground='#D7DDE5',highlightthickness=1)
        card.grid(row=row,column=column,rowspan=rowspan,sticky='nsew',padx=3,pady=2)
        tk.Label(card,text=label,bg='#F5F7FA',fg='#465467',anchor='w',
                 font=('Segoe UI',9,'bold')).pack(fill='x',padx=9,pady=(8,2))
        path_label=tk.Label(card,textvariable=file_var,bg='#F5F7FA',fg='#203049',
                            anchor='w',font=('Segoe UI',9,'bold'))
        path_label.pack(fill='x',padx=9)
        status=tk.Label(card,text='POR VERIFICAR',bg='#F5F7FA',fg='#64748B',
                        anchor='w',font=('Segoe UI',9))
        status.pack(fill='x',padx=9,pady=(2,8))
        # El detalle completo sigue disponible en el estado y en Archivos y conexión.
        return {'frame':card,'file':path_label,'status':status,'detail':None}

    def _open_advanced(self, page='Opciones'):
        """Navega a opciones o herramientas sin abrir otra ventana."""
        if page=='Opciones':
            self.main_tabs.select(self.settings_page)
            return
        self.main_tabs.select(self.utilities_page)
        self.tabs.select(self.extra_pages.get(page,self.extra_pages['Recuperación']))

    def _refresh_dashboard(self):
        """Refresca el modelo; nunca sobrescribe el progreso ni un error operativo."""
        try:
            state=ps.evaluate(self.source.get().strip(),self.sdb.get().strip(),self.verified,
                              source_changed=self.source_changed,sdb_changed=self.sdb_changed)
        except (OSError, TypeError, ValueError) as exc:
            self.log('Estado de archivos no disponible: '+str(exc))
            return
        self.dashboard=state
        src=self.source.get().strip()
        self.project_name.set(Path(src).name if src else 'Sin archivo CAD')
        view=ux.describe_model(state,source_changed=self.source_changed,
                               sdb_changed=self.sdb_changed)
        self._render_model_status(view)
        if hasattr(self,'b_compare') and not self.busy:self._buttons()

    def _render_model_status(self, view):
        """Canal persistente de la tarjeta: sin mensajes de tareas COM."""
        self.project_state.set(view.title)
        self.activity_status.set(view.detail)
        self.sync_hint.set(view.badge)
        self.banner_mode=view.tone
        colors={
            'neutral':('#E2E8F0','#334155'),
            'outdated':('#FEF3C7','#92400E'),
            'pending':('#FEF3C7','#92400E'),
            'current':('#DCFCE7','#166534'),
            'blocked':('#FEE2E2','#991B1B'),
        }
        if hasattr(self,'sync_banner'):
            bg,fg=colors[view.tone]
            self.sync_banner.configure(bg=bg,fg=fg)

    @staticmethod
    def _state_notification(state):
        """Interfaz de compatibilidad para las pruebas y clientes existentes."""
        return ux.describe_model(state).title

    @staticmethod
    def _state_detail(state):
        return ux.describe_model(state).detail

    def _show_action_help(self, action):
        """Explica bloqueos sin crear ventanas o desestabilizar la cabecera."""
        self._hovered_action=action
        self._render_action_help()

    def _render_action_help(self):
        message=(self._button_reasons.get(self._hovered_action,self._default_action_hint)
                 if self._hovered_action else self._default_action_hint)
        self.action_hint.set(message)

    def _recover_cad(self):
        """User-approved restoration of last accepted geometry, without changing SAP."""
        if self.busy:return
        source=Path(self.source.get().strip())
        if not associations.baseline_path(source).is_file():
            messagebox.showerror('Sin versión recuperable',
                'No existe una copia CAD de la última sincronización aceptada.',parent=self.root)
            return
        if not messagebox.askyesno('Restaurar geometría CAD',
                'Se restaurará el .SLDPRT de la última sincronización aceptada.\n\n'
                'CIERRA primero esta pieza en SOLIDWORKS.\n'
                'Se conservará una copia de tu CAD actual junto al archivo original.\n'
                'El SDB no se modificará. ¿Continuar?',parent=self.root):
            return
        try:
            backup=associations.recover_baseline(source)
        except Exception as exc:
            messagebox.showerror('Recuperación fallida',str(exc),parent=self.root)
            return
        self._clear_preview()
        self._refresh_dashboard()
        messagebox.showinfo('CAD recuperado',f'Geometría anterior restaurada.\nCopia del CAD editado: {backup}\nAbre la pieza en SOLIDWORKS y verifica el resultado.',parent=self.root)

    def _select_associated_sdb(self, source: Path):
        """Resolve a selected CAD to its associated SDB; never silently relink another SDB."""
        known=associations.get(source)
        if known is None:
            proposed=source.with_suffix('.sdb')
            if proposed.exists():
                # Existing model without association needs an explicit choice.
                if messagebox.askyesno('Modelo existente',
                    f'Existe {proposed.name} junto al CAD. ¿Seleccionarlo para verificar su vínculo?',parent=self.root):
                    self.sdb.set(str(proposed))
                    return
            self.sdb.set(str(proposed))
            return
        if known.is_file():
            self.sdb.set(str(known))
            return
        self.sdb.set('')
        if not messagebox.askyesno('SDB no localizado',
            f'El modelo asociado ya no está en:\n{known}\n\n¿Quieres buscarlo manualmente?',parent=self.root):
            return
        location=filedialog.askopenfilename(title='Localizar SDB asociado',
                                            filetypes=[('Modelo SAP2000','*.sdb')],parent=self.root)
        if not location:return
        try:
            associations.reassociate_moved_sdb(source,known,location)
        except Exception as exc:
            messagebox.showerror('Asociación no verificada',str(exc),parent=self.root)
            return
        self.sdb.set(str(Path(location).resolve()))
        self.log('SDB localizado y ruta de vínculo actualizada; compara antes de sincronizar.')

    def _create_or_recreate(self):
        """La casilla habilita la recreación, pero no autoriza el reemplazo."""
        if self.busy:
            return
        target_text=self.sdb.get().strip()
        if target_text and Path(target_text).is_file():
            if not self.allow_recreate.get() or not self._can_offer_recreate():
                messagebox.showwarning('Recreación no habilitada',
                    'Revisa el vínculo y marca «Permitir recrear el SDB existente».',
                    parent=self.root)
                return
            self._recreate_from_cad()
        else:
            self._init_project()

    def _can_offer_recreate(self):
        """Nunca habilitar una operación destructiva sobre asociación incompatible."""
        src, dest=self.source.get().strip(), self.sdb.get().strip()
        if not src or not dest or not Path(src).is_file() or not Path(dest).is_file():
            return False
        if Path(src).suffix.lower()!='.sldprt' or Path(dest).suffix.lower()!='.sdb':
            return False
        if self.dashboard and self.dashboard.link.kind=='error':
            return False
        try:
            associated=associations.get(Path(src))
            return associated is None or associated==Path(dest).resolve()
        except (ValueError, OSError):
            return False

    def _init_project(self):
        """Crear y vincular; si COM no da la instancia, conservar SDB sin mentir."""
        try:
            sw,target,axes,omit,tol=self._config()
            pf.require_supported_source(sw)
            if not sw.is_file(): raise ValueError('El .SLDPRT no existe.')
            if target.suffix.lower() != '.sdb': raise ValueError('El destino debe ser .SDB.')
            if pf.destination_occupied(target):
                raise ValueError('Ya existe SDB o vínculo con ese nombre.')
        except Exception as exc:
            messagebox.showerror('Crear SDB inicial',str(exc));return
        mode=self.axis_mode.get()
        custom=(self.axis_x.get(),self.axis_y.get(),self.axis_z.get())
        def job(log,progress):
            progress('Iniciando SAP2000 oculto para crear el SDB…')
            if pf.destination_occupied(target):
                raise RuntimeError('Otro proceso creó archivos con ese nombre. No se sobrescribirá el SDB.')
            # convert() invoca after_save dentro de la sesión SAP2000 que acaba
            # de crear y guardar el SDB. La vinculación debe usar ESA instancia,
            # no la sesión activa de otro proyecto en el escritorio del usuario.
            outcome={}
            def link_created_model(_saved_path):
                progress('Verificando barras para crear .cadlink.json…')
                try:
                    linked=sync.link_open(sw,target,axes,omit,tol,core,log,progress=progress)
                    outcome['link']=linked['link']
                except Exception as exc:
                    outcome['reason']=str(exc)
                    log('AVISO: SDB creado, pero vínculo pendiente: '+str(exc))
            nodes,frames=core.convert(sw,target,tol,omit,mode,custom,log,
                                      after_save=link_created_model, close_after=True)
            progress('SDB guardado · SAP2000 temporal cerrado.')
            if 'link' in outcome:
                return {'linked':True,'nodes':nodes,'frames':frames,'link':outcome['link'],
                        'sdb':str(target)}
            return {'linked':False,'nodes':nodes,'frames':frames,'sdb':str(target),
                    'reason':outcome.get('reason','La API no ejecutó la vinculación tras guardar.')}
        self._task('project_init',job)

    def _path_row(self,parent,label,var,browse,extra,command,open_command=None):
        row=ttk.Frame(parent);row.pack(fill='x',pady=(2,3))
        ttk.Label(row,text=label,width=14).pack(side='left')
        entry=ttk.Entry(row,textvariable=var)
        entry.pack(side='left',fill='x',expand=True,padx=(0,7))
        browse_button=ttk.Button(row,text='Examinar',command=browse)
        browse_button.pack(side='left',padx=(0,6))
        if label=='SAP2000':
            self.sdb_entry=entry
            self.sdb_browse_button=browse_button
            self.sdb_change_button=ttk.Button(row,text='Cambiar modelo',command=self._change_sdb)
            self.sdb_change_button.pack(side='left',padx=(0,6))
            self.connection_controls.extend((entry,browse_button,self.sdb_change_button))
        else:
            self.connection_controls.extend((entry,browse_button))
        if open_command is not None:
            if label=='SOLIDWORKS': self.b_open_sw=ttk.Button(row,text='Abrir archivo',command=open_command)
            else: self.b_open_sdb=ttk.Button(row,text='Abrir archivo',command=open_command)
            opener=self.b_open_sw if label=='SOLIDWORKS' else self.b_open_sdb
            opener.configure(text='Abrir')
            opener.pack(side='left',padx=(0,2))
            self.connection_controls.append(opener)
        extra_button=ttk.Button(row,text=extra,command=command)
        # Herramientas de detección/conexión permanecen fuera del flujo principal.
        self.connection_controls.append(extra_button)

    def _load_config(self):
        try:
            data=json.loads(CONFIG.read_text(encoding='utf-8'))
            for key,var in [('tolerance',self.tol),
                            ('axis_mode',self.axis_mode),
                            ('axis_x',self.axis_x),('axis_y',self.axis_y),('axis_z',self.axis_z),
                            ('auto_watch',self.auto_watch)]:
                if key in data:
                    value = data[key]
                    if key == 'axis_mode' and value not in (core.AXIS_SW, core.AXIS_KEEP, core.AXIS_CUSTOM):
                        value = core.AXIS_SW
                    var.set(value)
            if hasattr(self,'adjust_grid') and 'adjust_grid' in data:
                self.adjust_grid.set(bool(data['adjust_grid']))
        except (OSError,ValueError,TypeError): pass

    def _save_config(self):
        data={name:var.get() for name,var in [('source',self.source),('sdb',self.sdb),('tolerance',self.tol),
               ('omit_construction',self.omit),('axis_mode',self.axis_mode),('axis_x',self.axis_x),
               ('axis_y',self.axis_y),('axis_z',self.axis_z),('auto_watch',self.auto_watch),('adjust_grid',self.adjust_grid)]}
        try:
            CONFIG.parent.mkdir(parents=True,exist_ok=True)
            CONFIG.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
        except OSError: pass

    def _axis_update(self,*_):
        custom=self.axis_mode.get()==core.AXIS_CUSTOM
        locked=getattr(self,'_axes_locked',False)
        for box in self.axis_boxes: box.configure(state='readonly' if custom and not locked else 'disabled')
        if not custom:
            try:
                axis=core.axis_mapping(self.axis_mode.get(),('-Z','-X','Y'))
                for var,val in zip((self.axis_x,self.axis_y,self.axis_z),axis):
                    if var.get()!=val: var.set(val)
            except ValueError: pass
        if hasattr(self,'axis_mode_box'): self.axis_mode_box.configure(state='disabled' if locked else 'readonly')
        if hasattr(self,'axis_summary'):
            try:
                axes=core.axis_mapping(self.axis_mode.get(),
                    (self.axis_x.get(),self.axis_y.get(),self.axis_z.get()))
                self.axis_summary.set('Ejes CAD → SAP2000: '+', '.join(axes)+('  ·  Bloqueados' if locked else '  ·  Configuración inicial'))
            except ValueError:
                self.axis_summary.set('Ejes: configuración inválida')

    def _refresh_axis_lock(self):
        """La orientación de un vínculo existente es inmutable durante su vida."""
        locked=False
        source=self.source.get().strip()
        sdb=self.sdb.get().strip()
        if source and sdb:
            try:
                options=saved_options.load_link_options(Path(source),Path(sdb))
            except Exception:
                # Fallar cerrado: no permitir cambiar ejes en un vínculo ilegible.
                options=None
                if sync.s.sidecar(Path(sdb)).exists(): locked=True
            if options is not None:
                locked=True
                # Reproducir la transformación real del vínculo, sin negociar cambios.
                current=core.axis_mapping(self.axis_mode.get(),
                         (self.axis_x.get(),self.axis_y.get(),self.axis_z.get()))
                if current!=tuple(options.axes): self._apply_saved_options(options)
        self._axes_locked=locked
        self._axis_update()
        for axis_lock_label in getattr(self,'axis_lock_labels',()):
            axis_lock_label.configure(text=('Ejes bloqueados por el vínculo CAD–SDB' if locked
                             else 'Ejes configurables solo antes de crear el SDB'))

    def _sync_state(self, kind, text):
        """Notificación de evento en el canal inferior, no estado del modelo.

        Se conserva esta función para los callbacks existentes. El estado
        persistente se deriva siempre del Dashboard en _refresh_dashboard.
        """
        info=text.split('·',1)[0].strip().capitalize()
        if not self.busy and hasattr(self,'progress_label'):
            self.progress_label.set(info)

    def _clear_preview(self,*_):
        # Un par de archivos nunca comparado está POR VERIFICAR, no DESACTUALIZADO.
        # Solo se invalida explícitamente una comparación previa.
        had_check=(self.preview is not None or self.verified is not None)
        self.preview=None
        self.verified=None
        if hasattr(self,'table'):
            for row in self.table.get_children(): self.table.delete(row)
        if hasattr(self,'summary'):
            self.summary.set('Verificación desactualizada.' if had_check else 'Sin verificar.')
        if hasattr(self,'b_apply'): self.b_apply.configure(state='disabled')
        if hasattr(self,'sync_hint'):
            if had_check:
                self._sync_state('outdated', 'Desactualizado · Vuelve a verificar.')
            else:
                self._sync_state('neutral', 'Por verificar')

    def _file_changed(self,*_):
        self.allow_recreate.set(False)
        self.source_changed=False
        self.sdb_changed=False
        self.remaps.clear()
        # La selección CAD/SDB no inicia lectura: invalidar siempre los datos anteriores.
        self.structural_view.set('Sin consultar · Pulsa «Verificar sincronización» para cargar el modelo.')
        self.structural_view_path=None
        if hasattr(self,'frames_table'):
            self._clear_model_tables('Sin verificar · Pulsa «Verificar sincronización».')
        if hasattr(self,'remap_text'):self._render_remaps()
        self._comparison_action=None
        self._clear_preview()
        self._refresh_link_button()
        self._refresh_axis_lock()
        self._refresh_dashboard()

    def _clear_remaps(self):
        self.remaps.clear();self._clear_preview();self._render_remaps()

    def _render_remaps(self):
        self.remap_text.configure(state='normal');self.remap_text.delete('1.0','end')
        for old,new in self.remaps.items(): self.remap_text.insert('end',f'{ids.short_id(old)}  →  {ids.short_id(new)}\n')
        self.remap_text.configure(state='disabled')

    def _remap(self):
        old=self.old_options.get(self.old_choice.get());new=self.new_options.get(self.new_choice.get())
        if not old or not new:
            messagebox.showwarning('Reasociar ID','Selecciona la línea anterior y la nueva.');return
        if ids.sketch_name(old)!=ids.sketch_name(new):
            messagebox.showwarning('Reasociar ID','Ambos segmentos deben pertenecer al mismo croquis.');return
        if new in self.remaps.values() and self.remaps.get(old)!=new:
            messagebox.showwarning('Reasociar ID','La línea nueva ya está vinculada.');return
        if not messagebox.askyesno('Confirmar identidad','¿Comprobaste que las dos líneas representan el MISMO Frame SAP?'):
            return
        self.remaps[old]=new;self._render_remaps();self._compare()

    def _config(self):
        path=Path(self.source.get().strip());sdb=Path(self.sdb.get().strip())
        tol=float(self.tol.get().strip().replace(',','.'))
        if not math.isfinite(tol) or tol<=0: raise ValueError('La tolerancia debe ser positiva.')
        axes=core.axis_mapping(self.axis_mode.get(),
              (self.axis_x.get(),self.axis_y.get(),self.axis_z.get()))
        saved=saved_options.load_link_options(path,sdb)
        if saved is not None and tuple(axes)!=tuple(saved.axes):
            raise ValueError('La transformación de ejes está bloqueada por el vínculo existente. '
                             'Para cambiarla, recrea el SDB desde CAD con respaldo.')
        return path,sdb,axes,self.omit.get(),tol

    def _browse_sw(self):
        if self.busy:return
        path=filedialog.askopenfilename(filetypes=[('Pieza SOLIDWORKS','*.sldprt')])
        if path:
            self.source.set(str(Path(path).resolve()))
            try:
                self._select_associated_sdb(Path(path).resolve())
            except ValueError as exc:
                self.sdb.set('')
                messagebox.showerror('Asociación CAD dañada',str(exc),parent=self.root)
    def _browse_sdb(self):
        """Elegir destino NUEVO; no elegir un archivo existente para sobrescribirlo."""
        if self.busy:return
        if self.sdb.get().strip() and Path(self.sdb.get().strip()).is_file():
            return
        current=self.sdb.get().strip()
        path=filedialog.asksaveasfilename(title='Elegir ruta del nuevo SDB',
            defaultextension='.sdb',initialdir=str(Path(current).parent) if current else None,
            initialfile=Path(current).name if current else 'Modelo.sdb',
            filetypes=[('Modelo SAP2000','*.sdb')],parent=self.root)
        if not path:return
        candidate=Path(path).resolve()
        if candidate.suffix.lower()!='.sdb':
            messagebox.showerror('Ruta inválida','El archivo debe tener extensión .sdb.',parent=self.root)
            return
        if pf.destination_occupied(candidate):
            messagebox.showwarning('Destino ocupado',
                'El SDB o alguno de sus archivos auxiliares ya existe. '
                'No se sobrescribirá. Usa «Cambiar modelo» para seleccionar un SDB existente.',
                parent=self.root)
            return
        self.sdb.set(str(candidate))

    def _change_sdb(self):
        """Cambio explícito, sin modificar la asociación guardada del CAD."""
        if self.busy:return
        path=filedialog.askopenfilename(title='Seleccionar otro modelo SAP2000',
                    filetypes=[('Modelo SAP2000','*.sdb')],parent=self.root)
        if not path:return
        target=Path(path).resolve()
        source=self.source.get().strip()
        if source and Path(source).is_file():
            try:
                associated=associations.get(Path(source))
            except (ValueError,OSError) as exc:
                messagebox.showerror('Asociación no verificable',str(exc),parent=self.root)
                return
            if associated is not None and associated!=target:
                messagebox.showwarning('Otro modelo vinculado',
                    f'El CAD ya está asociado a:\n{associated}\n\n'
                    'No se cambiará el SDB sin verificar o recuperar primero la asociación.',
                    parent=self.root)
                return
        self.sdb.set(str(target))
    def _save_sdb(self):
        if self.busy:return
        path=filedialog.asksaveasfilename(defaultextension='.sdb',filetypes=[('SAP2000','*.sdb')])
        if path:self.sdb.set(path)

    def _detect_sw(self):
        def job(log,progress):
            progress('Buscando SOLIDWORKS abierto…')
            if sys.platform!='win32': raise RuntimeError('Requiere Windows y SOLIDWORKS abierto.')
            import win32com.client
            sw=win32com.client.GetActiveObject('SldWorks.Application')
            progress('Leyendo documento activo de SOLIDWORKS…')
            doc=core.sw_value(sw,'ActiveDoc')
            if doc is None: raise RuntimeError('No hay documento activo en SOLIDWORKS.')
            path=Path(str(core.sw_value(doc,'GetPathName')))
            if path.suffix.lower()!='.sldprt' or not path.is_file():
                raise RuntimeError('Activa y guarda primero tu pieza .SLDPRT.')
            return str(path)
        self._task('sw',job)

    def _connect(self):self._task('connect',lambda log,progress:sync.connection_info(progress=progress))

    def _open_sw(self):
        try:
            path=Path(self.source.get().strip())
            if not path.is_file() or path.suffix.lower()!='.sldprt':
                raise recovery.RecoveryBlocked('Selecciona un archivo .SLDPRT existente.')
        except (OSError,ValueError,recovery.RecoveryBlocked) as exc:
            messagebox.showerror('Abrir SOLIDWORKS',str(exc));return
        self._task('open_sw',lambda log,progress:recovery.open_selected_file(path,'.sldprt'))

    def _open_sdb(self):
        try:
            path=Path(self.sdb.get().strip())
            if not path.is_file() or path.suffix.lower()!='.sdb':
                raise recovery.RecoveryBlocked('Selecciona un archivo .SDB existente.')
        except (OSError,ValueError,recovery.RecoveryBlocked) as exc:
            messagebox.showerror('Abrir SAP2000',str(exc));return
        self._task('open_sdb',lambda log,progress:recovery.open_selected_file(path,'.sdb'))

    def _recreate_from_cad(self):
        """Operación destructiva explícita, distinta de sincronizar."""
        if self.busy:
            return
        try:
            source, target, axes, omit, tol = self._config()
            pf.require_supported_source(source)
            if not source.is_file():
                raise ValueError('Selecciona primero un .SLDPRT existente.')
            if target.suffix.lower() != '.sdb' or not target.is_file():
                raise ValueError('Selecciona un .SDB existente para reemplazar.')
            associated = associations.get(source)
            if associated is not None and associated != target.resolve():
                raise ValueError('El SDB elegido no coincide con la asociación del CAD.')
        except Exception as exc:
            messagebox.showerror('Recrear SDB', str(exc), parent=self.root)
            return
        message = (
            'Se creará un MODELO NUEVO con la geometría ACTUAL del SLDPRT.\n\n'
            'Se perderán del modelo activo TODOS los perfiles, materiales asignados, '
            'cargas, apoyos, liberaciones, combinaciones y demás datos estructurales.\n\n'
            'El SDB anterior y sus archivos auxiliares se guardarán en un respaldo '
            'recuperable antes de reemplazarlo.\n\n'
            'Guarda y CIERRA el modelo de destino en SAP2000 antes de continuar. '
            'El CAD debe estar guardado.\n\n'
            f'Modelo que se reemplazará:\n{target}\n\n¿Continuar?'
        )
        if not messagebox.askyesno('RECREACIÓN DESTRUCTIVA DEL SDB', message, parent=self.root):
            return
        typed = simpledialog.askstring('Confirmación obligatoria',
                   'Escribe exactamente RECREAR SDB para autorizar la pérdida de asignaciones:',
                   parent=self.root)
        if typed != 'RECREAR SDB':
            return
        mode = self.axis_mode.get()
        custom = (self.axis_x.get(), self.axis_y.get(), self.axis_z.get())
        from sw_sap_link.SAP2000 import recreate_from_cad
        self._task('recreate_from_cad',lambda log,progress:
            recreate_from_cad.recreate(source,target,axes,omit,tol,mode,custom,
                                      core,sync,log,progress))

    def _rebuild_sdb(self):
        try:
            target=Path(self.sdb.get().strip())
            snap=recovery.snapshot_from_link(sync.s.sidecar(target),target)
        except Exception as exc:
            messagebox.showerror('Reconstruir SDB',str(exc));return
        msg=(f'Se reconstruirá {snap.sdb.name} con {len(snap.frames)} Frames y '
             f'{len(snap.points)} nudos guardados en el JSON.\n\n'
             'ADVERTENCIA: El .cadlink.json no guarda perfiles, cargas, apoyos ni '
             'liberaciones. El nuevo SDB solo tendrá GEOMETRÍA; todos sus Frames '
             'quedarán con sección None. La geometría corresponde a la última vinculación, '
             'NO necesariamente al croquis actual.\n\n'
             'Debes guardar y CERRAR el archivo en SAP2000. Se hará un respaldo si '
             'el SDB existe. Si falla, se conservará el anterior.\n\n¿Continuar?')
        if not messagebox.askyesno('Recuperación de geometría (sin asignaciones)',msg,parent=self.root):return
        typed=simpledialog.askstring('Confirmación obligatoria',
                                    'Para reconstruir el SDB sin sus propiedades, escribe exactamente RECREAR SDB:',
                                    parent=self.root)
        if typed!='RECREAR SDB':return
        self._task('rebuild_sdb',lambda log,progress:recovery.recreate_sdb_from_link(target,log,progress))

    def _rebuild_link(self):
        try:
            cfg=self._config()
            source,target,axes,omit,tol=cfg
            if not source.is_file() or source.suffix.lower()!='.sldprt':
                raise recovery.RecoveryBlocked('Selecciona una pieza .SLDPRT existente.')
            if not target.is_file() or target.suffix.lower()!='.sdb':
                raise recovery.RecoveryBlocked('Selecciona el modelo .SDB existente.')
        except Exception as exc:
            messagebox.showerror('Reconstruir vínculo',str(exc));return
        if not messagebox.askyesno('Recrear vínculo (solo correspondencia)',
              'El vínculo anterior se guardará como respaldo y se intentará recrear '
              'por coincidencia EXACTA entre segmentos SW y Frames SAP2000.\n\n'
              'El .SDB NO se modificará. Si el número de barras no coincide o '
              'alguna línea es ambigua, se cancelará sin sobrescribir el vínculo.\n\n'
              'Guarda ambos modelos antes de continuar. ¿Proceder?',parent=self.root):return
        typed=simpledialog.askstring('Confirmación obligatoria',
               'Para reconstruir el vínculo, escribe exactamente RECREAR VINCULO:',parent=self.root)
        if typed!='RECREAR VINCULO':return
        self._task('rebuild_link',lambda log,progress:recovery.recreate_link_from_models(*cfg,core,log,progress))
    def _create_structure_table(self, parent, attribute, columns):
        area=ttk.Frame(parent)
        area.pack(fill='both',expand=True)
        tree=ttk.Treeview(area,columns=columns,show='headings',selectmode='browse')
        for column in columns:
            tree.heading(column,text=column)
            tree.column(column,width=170,stretch=True,anchor='w')
        scrollbar=ttk.Scrollbar(area,orient='vertical',command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side='left',fill='both',expand=True)
        scrollbar.pack(side='right',fill='y')
        setattr(self,attribute,tree)

    def _populate_model_tables(self):
        """Read ONLY the last accepted structural inventory; never query COM here."""
        path_text=self.sdb.get().strip()
        if not path_text or self.structural_view_path != path_text:
            self._clear_model_tables('Sin consultar · Pulsa «Leer modelo SAP2000».')
            return
        try:
            target=Path(path_text).resolve()
            path=structural.structure_sidecar(target)
            data=json.loads(path.read_text(encoding='utf-8'))
            if data.get('kind')!='sap2000-structural-snapshot' or Path(data.get('sdb','')).resolve()!=target:
                raise ValueError('El inventario no corresponde al SDB seleccionado.')
            frames=data.get('frames',{})
            points=data.get('points',{})
            if not isinstance(frames,dict) or not isinstance(points,dict):
                raise ValueError('Formato inválido del inventario.')
        except (OSError,TypeError,ValueError,KeyError) as exc:
            self._clear_model_tables('No se pueden mostrar propiedades: '+str(exc))
            return
        for tree in (self.frames_table,self.points_table):
            for item in tree.get_children(): tree.delete(item)
        def count(value):
            return len(value) if isinstance(value,list) else 'No leído'
        for name,obj in sorted(frames.items()):
            loads=obj.get('loads') or {}
            self.frames_table.insert('', 'end',values=(name,obj.get('section') if obj.get('section') is not None else 'No leído',
                count(loads.get('point')),count(loads.get('distributed'))))
        for name,obj in sorted(points.items()):
            rest=obj.get('restraint')
            support='Sí' if isinstance(rest,list) and any(rest) else ('No' if isinstance(rest,list) else 'No leído')
            self.points_table.insert('', 'end',values=(name,support,count(obj.get('load_force')),count(obj.get('load_displacement'))))
        errors=data.get('coverage',{}).get('errors',[])
        self.model_notice.set(f'Última lectura: {len(frames)} barras · {len(points)} nodos · {len(errors)} avisos. '
                              'Inventario parcial: algunas propiedades pueden no estar cubiertas.')

    def _clear_model_tables(self,message):
        for tree in (getattr(self,'frames_table',None),getattr(self,'points_table',None)):
            if tree is not None:
                for item in tree.get_children(): tree.delete(item)
        if hasattr(self,'model_notice'): self.model_notice.set(message)

    def _save_structure(self, automatic=False):
        """Inventario de SOLO LECTURA. No altera geometría ni asignaciones.

        Durante comparación puede invocarse automáticamente, pero jamás se
        publica un inventario de otra sesión ni reemplaza uno mejor por otro
        con más fallos críticos.
        """
        if self.busy:
            return
        try:
            path=Path(self.sdb.get().strip()).resolve()
            if not path.is_file():
                raise ValueError('Selecciona primero un SDB existente.')
        except Exception as exc:
            if not automatic: messagebox.showerror('Guardar propiedades',str(exc))
            return
        if not automatic:
            self.structural_view.set('Consultando el SDB · leyendo perfiles, cargas y apoyos…')
            self.main_tabs.select(self.struct_page)
        self._task('struct_auto' if automatic else 'struct',
                   lambda log,progress:self._capture_sdb_structure(path,log,progress))

    @staticmethod
    def _capture_sdb_structure(path, log, progress):
        from sw_sap_link.SAP2000.sap_vivo import selected_sdb_session
        with selected_sdb_session(path, progress=progress):
            result=structural.capture_active(path, log, progress=progress)
            result['sdb']=str(path)
            result['sdb_stamp']=ps.stamp(path)
            return result

    def _refresh_link_button(self):
        if not hasattr(self,'b_link'):return
        # El texto es estable; las condiciones para habilitarlo viven en _buttons.
        self.b_link.configure(text='Crear vínculo')
        self._buttons()

    def _apply_saved_options(self, options):
        """Adapta la GUI sin modificar SOLIDWORKS, SAP2000 ni el manifiesto."""
        if options.axes==('-Z','-X','Y'):
            self.axis_mode.set(core.AXIS_SW)
        elif options.axes==('X','Y','Z'):
            self.axis_mode.set(core.AXIS_KEEP)
        else:
            self.axis_mode.set(core.AXIS_CUSTOM)
            self.axis_x.set(options.axes[0])
            self.axis_y.set(options.axes[1])
            self.axis_z.set(options.axes[2])
        self.omit.set(options.omit_construction)
        self.tol.set(f'{options.tolerance_mm:.12g}')
        self._save_config()
        self.log('Opciones originales restauradas de '+str(options.link_path)+': '
                 f'ejes={options.axes}, omitir construcción={options.omit_construction}, '
                 f'tolerancia={options.tolerance_mm:g} mm. No se modificó el modelo.')

    def _restore_link_options(self):
        try:
            cfg=self._config()
            options=saved_options.load_link_options(cfg[0],cfg[1])
            if options is None:
                messagebox.showinfo('Sin vínculo','Este SDB todavía no tiene archivo .cadlink.json. '
                                    'Primero vincula el modelo original.')
                return
            diffs=saved_options.option_differences(cfg[2],cfg[3],cfg[4],options)
            if not diffs:
                messagebox.showinfo('Opciones correctas','La configuración ya coincide con el vínculo guardado.')
                return
            if not messagebox.askyesno('Recuperar opciones originales',
                 'Configuración diferente de la vinculación original:\n\n' +
                 '\n'.join(diffs) + '\n\n¿Restaurar estas opciones en la GUI?\n'
                 'No se modificará ningún SDB ni el archivo de vínculo.'):
                return
            self._apply_saved_options(options)
            messagebox.showinfo('Opciones restauradas','Ya puedes pulsar Comparar cambios.')
        except Exception as exc:
            messagebox.showerror('Opciones del vínculo',str(exc))

    def _link(self):
        try:
            cfg=self._config()
            options=saved_options.load_link_options(cfg[0],cfg[1])
        except Exception as exc:
            messagebox.showerror('Vinculación',str(exc));return
        if options is not None:
            self.log('Ya existe un vínculo para este SDB: no se volverá a vincular.')
            self._compare()
            return
        # Crear el vínculo con el SDB SELECCIONADO, no con el modelo que esté
        # activo en otra sesión del usuario. La sesión privada se cierra siempre.
        def link_selected(log, progress):
            from sw_sap_link.SAP2000.sap_vivo import session_for_sdb
            with session_for_sdb(cfg[1], progress=progress):
                return sync.link_open(*cfg, core, log, progress=progress)
        self._task('link', link_selected)

    def _verify_start(self):
        """Leer y comparar los modelos, sin aplicar cambios al SDB."""
        if self.busy:
            return
        self._comparison_action='verify'
        self._compare()

    def _sync_start(self):
        """Recomparar antes de aplicar: nunca reutilizar una verificación obsoleta."""
        if self.busy:
            return
        self._comparison_action='sync'
        self._compare()

    def _compare(self):
        try:
            cfg=self._config()
            options=saved_options.load_link_options(cfg[0],cfg[1])
            if options is not None:
                differences=saved_options.option_differences(cfg[2],cfg[3],cfg[4],options)
                if differences:
                    if not messagebox.askyesno('Configuración del vínculo',
                        'La configuración actual no coincide con la usada al vincular:\n\n' +
                        '\n'.join(differences) +
                        '\n\n¿Restaurar la configuración original y comparar?\n'
                        'Esta operación es solo de lectura en SAP2000.'):
                        return
                    self._apply_saved_options(options)
                    cfg=self._config()
                    if saved_options.option_differences(cfg[2],cfg[3],cfg[4],options):
                        raise RuntimeError('No se logró recuperar la configuración original. '
                                           'No se hará la comparación.')
        except Exception as exc:
            self._comparison_action=None
            messagebox.showerror('Verificación geométrica',str(exc));return
        remaps=dict(self.remaps)
        if self._comparison_action=='verify':
            self.structural_view_path=None
            self.structural_view.set('Verificando modelo SAP2000…')
            self._clear_model_tables('Esperando lectura de propiedades del SDB…')
        self._clear_preview()
        self._task('compare',lambda log,progress:sync.compare_open(*cfg,core,log,remaps=remaps,progress=progress))
    def _loss_report(self, preview):
        """Known losses only. Never asserts an exhaustive structural inventory."""
        removed=[item['frame'] for item in preview.get('removed_bars',[])]
        lines=[f'{len(removed)} barra(s) a eliminar: '+', '.join(removed[:15])]
        snap=pf.structure_path(self.sdb.get())
        if not snap.is_file():
            lines.append('No existe inventario estructural: las cargas y asignaciones afectadas no se pueden enumerar.')
            return '\n'.join(lines)
        try:
            data=json.loads(snap.read_text(encoding='utf-8'))
            frames=data['frames']; points=data['points']
        except (OSError,ValueError,KeyError,TypeError):
            return '\n'.join(lines+['Inventario ilegible; la evaluación de pérdidas es incompleta.'])
        for name in removed[:20]:
            info=frames.get(name,{})
            if not isinstance(info,dict): continue
            loads=info.get('loads') or {}
            summary=[]
            if info.get('section') not in (None,'','None'): summary.append('perfil '+str(info['section']))
            if isinstance(loads,dict):
                for kind,value in loads.items():
                    if value is None:summary.append(kind+' (no leído)')
                    elif value:summary.append(f'{len(value)} carga(s) {kind}')
            if info.get('releases'):summary.append('liberaciones (revisar)')
            if summary:lines.append(f'{name}: '+', '.join(summary))
        for name in preview.get('orphan_points',[]):
            info=points.get(name,{})
            if info:lines.append(f'Nudo {name}: revisar apoyo y cargas; se intenta conservar como punto especial.')
        cov=data.get('coverage',{})
        if not cov.get('complete',False):
            lines.append('ADVERTENCIA: el inventario no cubre todas las cargas, restricciones ni objetos de SAP2000.')
        return '\n'.join(lines)

    def _undo_sdb(self):
        """Explicit rollback of the last published SDB, requiring SAP2000 closed."""
        from sw_sap_link.SAP2000 import safe_publish
        if self.busy:
            messagebox.showwarning('Sincronizador ocupado','Termina la operación actual antes de restaurar.')
            return
        try:
            sdb=Path(self.sdb.get().strip()).resolve()
            backups=sdb.parent/'.CAD_SAP_Link_Backups'
            records=[]
            if backups.is_dir():
                for folder in backups.iterdir():
                    info=folder/'backup.json'
                    if not info.is_file():continue
                    try:
                        meta=json.loads(info.read_text(encoding='utf-8'))
                        if Path(meta.get('original_sdb','')).resolve()==sdb and meta.get('status')=='published':
                            records.append(folder)
                    except (OSError,ValueError,TypeError):pass
            if not records:
                messagebox.showinfo('Sin respaldo','No existe una sincronización publicada que se pueda deshacer.')
                return
            folder=max(records,key=lambda p:p.name)
            if not messagebox.askyesno('Deshacer última sincronización',
                    'Se restaurará la versión anterior de:\n'+str(sdb)+'\n\n'
                    'Cierra primero el archivo SDB en SAP2000 y guarda tus cambios si corresponde.\n'
                    'Se guardará además una copia de la versión actual, para poder recuperarla.\n\n'
                    'Respaldo: '+str(folder)+'\n\n¿Restaurar?',parent=self.root):return
            # Do not replace a file that is known to be currently open in SAP2000.
            try:
                sap=sync.live.connect_sap()
                if sync.live.active_path(sap.SapModel)==sdb:
                    raise RuntimeError('El modelo seleccionado sigue abierto en SAP2000. Ciérralo antes de restaurar.')
            except sync.live.SyncBlocked:
                pass  # No accessible user SAP session.
            safety=safe_publish.restore_backup(sdb,folder,confirm=True)
            messagebox.showinfo('SDB restaurado',
                'Se restauró la versión anterior.\nRespaldo del estado sustituido: '+str(safety),parent=self.root)
            self._clear_preview()
            self._refresh_dashboard()
        except Exception as exc:
            messagebox.showerror('No se pudo deshacer',str(exc),parent=self.root)

    def _apply(self):
        if not self.preview or not self.preview['can_apply'] or self.preview['blocked_reason']:
            return
        p=dict(self.preview)
        if p['removed_bars']:
            if associations.baseline_path(self.source.get()).is_file():
                recover=messagebox.askyesnocancel('Pérdidas potenciales en SAP2000',
                    self._loss_report(p)+'\n\n'
                    'Sí: recuperar geometría CAD de la última sincronización (SAP queda intacto).\n'
                    'No: revisar la confirmación de eliminación.\n'
                    'Cancelar: no hacer nada.\n\n'
                    '¿Deseas recuperar la versión anterior?',parent=self.root)
                if recover is None:return
                if recover:
                    self._recover_cad()
                    return
            labels=', '.join(x['frame'] for x in p['removed_bars'][:15])
            ans=simpledialog.askstring('Confirmar eliminación de Frames',
                self._loss_report(p)+'\n\n'
                'Las cargas y asignaciones del Frame eliminado pueden desaparecer; revisa también nudos afectados. '\
                'Se intentarán preservar los nudos aislados como puntos especiales.\n\nEscribe ELIMINAR para continuar:',parent=self.root)
            if ans!='ELIMINAR':return
        # SAP2000 no expone aquí un indicador de cambios sin guardar verificable.
        # Nunca asumir que el archivo guardado representa los cambios en memoria.
        if p.get('session_mode') == 'abierto':
            if not messagebox.askokcancel('SAP2000 abierto · verificar guardado',
                    'El modelo SAP2000 está abierto. Esta versión no puede confirmar '
                    'si hay cambios sin guardar.\n\n'
                    'Antes de continuar, guarda el modelo desde SAP2000. '
                    'Si todavía tienes cambios pendientes, pulsa Cancelar, guárdalos '
                    'y vuelve a pulsar Sincronizar.\n\n'
                    '¿Confirmas que el modelo ya está guardado?',parent=self.root):
                return
        grid_requested=bool(self.adjust_grid.get())
        # Los cambios geométricos no destructivos no requieren otra confirmación.
        # La comparación y el motor siguen validando el SDB antes de publicar.
        try:cfg=self._config()
        except Exception as exc:messagebox.showerror('Configuración',str(exc));return
        self._task('apply',lambda log,progress:sync.apply_open(p,*cfg,core,log,
                                                 confirm_deletions=bool(p['removed_bars']),progress=progress,adjust_grid=grid_requested))

    def _toggle_only_changes(self):
        self.show_all.set(not self.only_changes.get())
        self._refresh_table()

    def _toggle_advanced_details(self):
        self._update_table_columns()
        self._refresh_table()

    def _update_table_columns(self):
        if not hasattr(self,'table'):
            return
        self._hide_cp_tooltip()
        visible=self.all_columns if self.advanced_details.get() else self.basic_columns
        self.table.configure(displaycolumns=visible)
        self._schedule_column_fit()

    def _schedule_column_fit(self):
        """Coalesce cambios de tamaño: sin recalcular por cada pixel/redibujado."""
        if not hasattr(self,'table') or self._autosize_job is not None:
            return
        self._autosize_job=self.root.after_idle(self._fit_columns_to_content)

    def _fit_columns_to_content(self):
        """Ancho según encabezado y valores visibles, limitado para mantener la tabla usable."""
        self._autosize_job=None
        if not self.table.winfo_exists():
            return
        body_font_name=ttk.Style(self.root).lookup('Treeview','font') or 'TkDefaultFont'
        heading_font_name=ttk.Style(self.root).lookup('Treeview.Heading','font') or 'TkHeadingFont'
        try: body_font=tkfont.nametofont(body_font_name)
        except tk.TclError: body_font=tkfont.nametofont('TkDefaultFont')
        try: heading_font=tkfont.nametofont(heading_font_name)
        except tk.TclError: heading_font=tkfont.nametofont('TkHeadingFont')
        visible=self.all_columns if self.advanced_details.get() else self.basic_columns
        rows=[self.table.item(item,'values') for item in self.table.get_children()]
        total=0
        widths={}
        for name in visible:
            idx=self.all_columns.index(name)
            label,min_width,max_width=self.column_settings[name]
            measured=max([heading_font.measure(label)+24]+[
                body_font.measure(str(row[idx]))+22 for row in rows if len(row)>idx])
            widths[name]=max(min_width,min(measured,max_width))
            total+=widths[name]
        # Si sobra espacio, aprovecharlo en las dos columnas de texto variable.
        available=self.table.winfo_width()-24
        extra=max(0,available-total)
        for name in ('sw','profile','type'):
            if name in widths and extra:
                cap=self.column_settings[name][2]
                add=min(extra,max(0,cap-widths[name]))
                widths[name]+=add;extra-=add
        for name,width in widths.items():
            if int(self.table.column(name,'width'))!=int(width):
                self.table.column(name,width=width)

    def _preview_hover(self,event):
        """Tooltip solo sobre la celda CP; no altera la selección de Frames."""
        region=self.table.identify_region(event.x,event.y)
        if not self.advanced_details.get() or region not in ('cell','heading'):
            self._hide_cp_tooltip();return
        column=self.table.identify_column(event.x)
        displayed=self.table['displaycolumns']
        try:
            col_name=displayed[int(column[1:])-1]
        except (ValueError,IndexError,TypeError):
            self._hide_cp_tooltip();return
        if region=='heading':
            if col_name!='cp':
                self._hide_cp_tooltip();return
            target=('__heading__','CP')
            if target==self._tip_target:return
            self._hide_cp_tooltip()
            self._tip_target=target
            self._tip_job=self.root.after(400,lambda t=target:self._show_cp_tooltip(
                t, 'CP = Cardinal Point (punto cardinal).\n'
                   'Es la referencia de inserción de la sección en su plano local 2–3.\n'
                   'Coloca el cursor sobre CP1, CP10, etc. para ver su significado.'))
            return
        row_id=self.table.identify_row(event.y)
        if col_name!='cp' or not row_id:
            self._hide_cp_tooltip();return
        row=self.table.item(row_id,'values')
        if len(row)<=self.all_columns.index('cp'):
            self._hide_cp_tooltip();return
        cp_value=str(row[self.all_columns.index('cp')])
        if not cp_value.startswith('CP') or not cp_value[2:].isdigit():
            self._hide_cp_tooltip();return
        target=(row_id,cp_value)
        if target==self._tip_target:
            return
        self._hide_cp_tooltip()
        self._tip_target=target
        message=fv.cardinal_tooltip(int(cp_value[2:]))
        self._tip_job=self.root.after(400,lambda t=target,m=message:self._show_cp_tooltip(t,m))

    def _show_cp_tooltip(self,target,message):
        self._tip_job=None
        if target!=self._tip_target: return
        self.progress_label.set(message.replace('\n',' · '))
        self._tip_window=None

    def _hide_cp_tooltip(self):
        if self._tip_job is not None:
            try:self.root.after_cancel(self._tip_job)
            except tk.TclError:pass
            self._tip_job=None
        self._tip_window=None
        self._tip_target=None

    def _refresh_table(self):
        if self.preview is not None:
            self._render_compare(self.preview)

    def _highlight(self):
        self._buttons()
        choices=self.table.selection()
        if not choices:return
        names=list(dict.fromkeys(self.table.item(row,'values')[1] for row in choices
                                 if self.table.item(row,'values') and
                                 self.table.item(row,'values')[1] not in ('','(nuevo)')))
        if not names:return
        chosen_path=Path(self.sdb.get())
        self._task('highlight',lambda log,progress:sync.highlight_frames(chosen_path,names,log,progress=progress))

    def _input_signature(self):
        """Captura las opciones de la GUI usadas al iniciar una comparación."""
        return (self.source.get(),self.sdb.get(),self.tol.get(),self.omit.get(),
                self.axis_mode.get(),self.axis_x.get(),self.axis_y.get(),self.axis_z.get(),
                tuple(sorted(self.remaps.items())))

    def _task(self,kind,fn):
        if self.busy:return
        self.busy=True
        self.started_at=time.monotonic()
        self.progress_meter=LogicalProgress(kind)
        if kind=='compare':
            self.running_input_signature=self._input_signature()
            try: self.running_source_stamp=Path(self.source.get().strip()).stat().st_mtime_ns
            except OSError: self.running_source_stamp=None
            try: self.running_sdb_stamp=Path(self.sdb.get().strip()).stat().st_mtime_ns
            except OSError: self.running_sdb_stamp=None
        if str(self.progress_bar.cget('mode')) == 'indeterminate':
            self.progress_bar.stop()
        self.progress_bar.configure(mode='determinate',maximum=100,value=0)
        self._progress_display({'phase':'Iniciando '+kind+'…'})
        self._buttons();self.log('>>> '+kind.upper())
        def worker():
            ready=False
            def update(phase, done=None, total=None):
                # Los bucles contados aportan progreso real por etapa.
                # Esperas COM sin contador no mueven artificialmente la barra.
                self.queue.put(('progress',{'phase':str(phase),'done':done,'total':total}))
            def report(message):
                message=str(message)
                self.queue.put(('log',message))
                if kind=='create': update(message)
            try:
                if sys.platform=='win32':
                    import pythoncom
                    pythoncom.CoInitialize();ready=True
                try:out=fn(report, update)
                finally:
                    if ready:pythoncom.CoUninitialize()
                self.queue.put((kind,out))
            except Exception as exc:
                self.queue.put(('error',(kind,str(exc),traceback.format_exc())))
        threading.Thread(target=worker,daemon=False).start()

    def _progress_display(self, event):
        stage=event.get('phase','Trabajando…')
        self.progress_last_phase=stage
        done,total=event.get('done'),event.get('total')
        pct,step,steps=self.progress_meter.update(stage,done,total)
        counted=(isinstance(done,int) and isinstance(total,int) and total>0 and
                 0<=done<=total)
        # No fingir porcentaje cuando una llamada COM no expone progreso medible.
        if counted:
            if str(self.progress_bar.cget('mode')) == 'indeterminate':
                self.progress_bar.stop()
            self.progress_bar.configure(mode='determinate',maximum=100,value=pct)
        elif str(self.progress_bar.cget('mode')) != 'indeterminate':
            self.progress_bar.configure(mode='indeterminate',value=0)
            self.progress_bar.start(18)
        detail=f' · {done}/{total} elementos' if counted else ''
        phase=f' · etapa {step}/{steps}' if steps and step else ''
        elapsed=(int(time.monotonic()-self.started_at) if self.started_at is not None else 0)
        self.progress_label.set(f'{stage}{detail}{phase} · {elapsed} s' if self.busy else stage)

    def _progress_finish(self, failed=False):
        if str(self.progress_bar.cget('mode')) == 'indeterminate':
            self.progress_bar.stop()
        self.progress_bar.configure(mode='determinate',maximum=100,
                                    value=self.progress_meter.last_percent if failed else 100)
        elapsed=int(time.monotonic()-self.started_at) if self.started_at is not None else 0
        self.progress_label.set(('Error' if failed else 'Finalizado')+f' · {elapsed} s')
        self.started_at=None

    def _buttons(self):
        """Botones principales siempre visibles; solo cambia su disponibilidad."""
        for name in ('b_select_cad','b_restore','b_init','b_recover_cad','b_open_sw','b_open_sdb',
                     'b_rebuild_sdb','b_rebuild_link','b_struct'):
            widget=getattr(self,name,None)
            if widget:widget.configure(state='disabled' if self.busy else 'normal')
        for control in getattr(self,'connection_controls',()):
            control.configure(state='disabled' if self.busy else 'normal')
        if hasattr(self,'b_highlight'):
            choices=self.table.selection() if hasattr(self,'table') else ()
            names={self.table.item(row,'values')[1] for row in choices
                   if self.table.item(row,'values') and
                   self.table.item(row,'values')[1] not in ('','(nuevo)')}
            enabled=not self.busy and bool(names)
            self.b_highlight.configure(state='normal' if enabled else 'disabled',
                text='Resaltar en SAP2000')
        if not hasattr(self,'b_compare'):
            return
        src=self.source.get().strip()
        sap=self.sdb.get().strip()
        source_ok=bool(src) and Path(src).is_file()
        sdb_ok=bool(sap) and Path(sap).is_file()
        linked=sdb_ok and pf.any_geometry_file(sap) and not (
            self.dashboard and self.dashboard.link.kind=='error')
        ready=source_ok and sdb_ok
        # La ruta es editable únicamente al preparar un archivo nuevo.
        # Si el SDB aparece o desaparece externamente, el estado se recalcula.
        has_source=source_ok and Path(src).suffix.lower()=='.sldprt'
        recreation_possible=self._can_offer_recreate() if sdb_ok else False
        if hasattr(self,'sdb_entry'):
            self.sdb_entry.configure(state='readonly' if sdb_ok else
                                     ('normal' if has_source and not self.busy else 'disabled'))
            self.sdb_browse_button.configure(state='normal' if has_source and not sdb_ok and not self.busy else 'disabled')
            self.sdb_change_button.configure(state='normal' if has_source and not self.busy else 'disabled')
        if hasattr(self,'recreate_line'):
            if sdb_ok and not self.recreate_line.winfo_manager():
                self.recreate_line.pack(fill='x',pady=(4,3),before=self.sdb_path_hint_widget)
            elif not sdb_ok and self.recreate_line.winfo_manager():
                self.recreate_line.pack_forget()
            self.recreate_check.configure(state='normal' if recreation_possible and not self.busy else 'disabled')
            if not has_source:
                hint='Selecciona primero un archivo CAD.'
            elif sdb_ok and not recreation_possible:
                hint='SDB existente · Ruta protegida. Recreación no disponible.'
            elif sdb_ok:
                hint='SDB existente · Ruta protegida. Usa «Cambiar modelo» para elegir otro.'
            else:
                hint='SDB nuevo · Elige una ruta libre.'
            self.sdb_path_hint.set(hint)
        if not recreation_possible and self.allow_recreate.get():
            self.allow_recreate.set(False)
        init_ready=(has_source and bool(sap) and not sdb_ok and not pf.destination_occupied(sap))
        enabled=(recreation_possible and self.allow_recreate.get()) if sdb_ok else init_ready
        create_text='Recrear SDB' if (sdb_ok and self.allow_recreate.get()) else 'Crear SDB inicial'
        self.b_init.configure(text=create_text,
                              state='normal' if enabled and not self.busy else 'disabled')
        self.b_link.configure(text='Crear vínculo',
                              state='normal' if ready and not linked and not self.busy else 'disabled')
        self.b_verify.configure(text='Verificar',
                                state='normal' if ready and linked and not self.busy else 'disabled')
        verification_valid=(
            bool(self.verified) and ready and linked and
            not self.source_changed and not self.sdb_changed and
            ps.stamp(Path(self.source.get())) == self.verified.get('source_stamp') and
            ps.stamp(Path(self.sdb.get())) == self.verified.get('sdb_stamp')
        )
        can_sync=(
            verification_valid and bool(self.preview) and
            bool(self.preview.get('can_apply')) and
            not self.preview.get('blocked_reason')
        )
        self.b_compare.configure(text='Sincronizar', state='normal' if can_sync and not self.busy else 'disabled')
        can_apply=bool(self.preview and self.preview.get('can_apply') and
                       not self.preview.get('blocked_reason'))
        self.b_apply.configure(state='normal' if can_apply and not self.busy else 'disabled')
        self.b_struct_main.configure(text='Leer modelo', state='normal' if sdb_ok and not self.busy else 'disabled')
        guidance=ux.guide_actions(busy=self.busy,source_ok=has_source,sdb_ok=sdb_ok,
                                  linked=linked,can_verify=ready and linked,
                                  can_sync=can_sync,can_create=init_ready,
                                  can_link=ready and not linked,
                                  recreate_possible=recreation_possible,
                                  recreate_checked=self.allow_recreate.get(),
                                  has_sdb_target=bool(sap),
                                  model_code=ux.describe_model(
                                      self.dashboard,source_changed=self.source_changed,
                                      sdb_changed=self.sdb_changed).code if self.dashboard else 'unverified')
        self._button_reasons=guidance.reasons
        self._default_action_hint=guidance.instruction
        self._render_action_help()
        # Mantener la recreación identificada visualmente como operación destructiva.
        self.b_init.configure(style='Destructive.TButton' if sdb_ok and self.allow_recreate.get()
                              else 'Secondary.TButton')

    def _poll(self):
        try:
            while True:
                kind,payload=self.queue.get_nowait()
                if kind=='log':self.log(payload);continue
                if kind=='progress':
                    self._progress_display(payload)
                    continue
                self.busy=False
                self._progress_finish(failed=(kind=='error'))
                if kind=='error':
                    op,detail,trace=payload
                    self.log('ERROR: '+trace)
                    if op in ('compare','apply'):
                        self._comparison_action=None
                        self._clear_preview()
                        self._sync_state('blocked','NO VERIFICADO · Error en '+op+'. Revisa el Registro y vuelve a comparar.')
                    if op == 'struct':
                        self.structural_view_path=None
                        self._clear_model_tables('No se pudo leer SAP2000. Revisa el error e inténtalo de nuevo.')
                        self.structural_view.set('No se pudo consultar el estado SAP2000. Revisa el error y vuelve a intentar.')
                    if op == 'struct_auto':
                        self.structural_view_path=None
                        self.structural_view.set('No se pudieron consultar las propiedades del SDB.')
                        self._clear_model_tables('Lectura incompleta · Revisa el registro técnico; la geometría verificada permanece visible.')
                        self.log('AVISO: no se actualizó el .structdata.json automáticamente: '+detail[:400])
                    else:
                        messagebox.showerror('Error en '+op,detail[:1500])
                elif kind=='project_init':
                    if payload.get('linked'):
                        try:
                            associations.remember(self.source.get(),payload['sdb'])
                            associations.save_baseline(self.source.get())
                        except Exception as exc:
                            messagebox.showwarning('Respaldo CAD no creado',str(exc),parent=self.root)
                    self._clear_preview()
                    self._refresh_link_button()
                    if payload['linked']:
                        self._sync_state('outdated',
                            'SDB INICIAL CREADO · geometría vinculada. Asigna propiedades en SAP2000.')
                        messagebox.showinfo('Modelo inicial creado',
                            f"Modelo: {payload['sdb']}\nVínculo: {payload['link']}\n"+
                            'Inventario de propiedades: pendiente.\n\n'
                            'Asigna perfiles, cargas y apoyos en SAP2000 y guarda el SDB.\n'
                            'Luego compara o actualiza el inventario estructural.')
                    else:
                        self._sync_state('outdated','MODELO CREADO · Falta vincular .cadlink.json. '
                                        'Vincula el SDB existente después de revisar la causa indicada.')
                        messagebox.showwarning('Modelo creado; vínculo pendiente',
                            f"Modelo creado: {payload['sdb']}\n"+
                            'Aún NO se creó .cadlink.json.\n\nMotivo: '+payload['reason']+
                            '\n\nNo vuelvas a crear el SDB. Si necesitas vincularlo manualmente, '
                            'abre ese mismo archivo en SAP2000 y pulsa «Crear vínculo SW ↔ SAP2000».')
                elif kind=='sw':
                    self.source.set(payload);self.sw_status.set('Pieza abierta: '+Path(payload).name)
                elif kind=='connect':
                    self.sdb.set(payload['path'])
                    self.sap_status.set(f"SAP conectado: {Path(payload['path']).name} · {payload['frames']} barras")
                elif kind in ('open_sw','open_sdb'):
                    self.log('Se solicitó abrir el archivo: '+payload)
                    if kind=='open_sdb':
                        self.sap_status.set('Archivo enviado a Windows: conecta al SAP2000 abierto para leer el modelo.')
                    else:
                        self.sw_status.set('Archivo enviado a SOLIDWORKS: '+Path(payload).name)
                elif kind=='recreate_from_cad':
                    self.allow_recreate.set(False)
                    self._clear_preview()
                    self._refresh_link_button()
                    self._sync_state('outdated',
                        'SDB RECREADO DESDE CAD · Modelo sin asignaciones estructurales. Vuelve a comparar.')
                    messagebox.showwarning('SDB recreado desde SOLIDWORKS',
                        f"Modelo reemplazado: {payload['sdb']}\n"
                        f"Barras: {payload['frames']} · Nudos: {payload['nodes']}\n"
                        f"Respaldo recuperable: {payload['backup']}\n\n"
                        'Los perfiles, cargas, apoyos y otras propiedades anteriores NO se conservaron.\n'
                        'Abre el SDB en SAP2000 y asigna las propiedades necesarias.',
                        parent=self.root)
                elif kind=='rebuild_sdb':
                    self._clear_preview();self._refresh_link_button()
                    self.sap_status.set('SDB reconstruido · abre la nueva copia en SAP2000 y vuelve a conectar.')
                    self._sync_state('outdated','RECONSTRUCCIÓN FINALIZADA · Abre el nuevo SDB y pulsa «Comparar SOLIDWORKS con SAP2000».')
                    messagebox.showwarning('SDB geométrico reconstruido',
                        f"{payload['frames']} Frames, {payload['nodes']} nudos.\n"
                        'NO se recuperaron perfiles, cargas, apoyos ni liberaciones.\n'
                        f"Respaldo del SDB anterior: {payload['backup'] or 'No existía'}\n\n"
                        'Abre el nuevo SDB en SAP2000 y revisa su geometría.')
                elif kind=='rebuild_link':
                    self._clear_preview();self._refresh_link_button()
                    self.root.after(120, lambda:self._save_structure(automatic=True))
                    self._sync_state('outdated','VÍNCULO RECREADO · Pulsa «Comparar SOLIDWORKS con SAP2000» para verificarlo.')
                    messagebox.showinfo('Vínculo reconstruido',
                        f"{payload['frames']} correspondencias y {payload['nodes']} nudos.\n"
                        f"Vínculo: {payload['path']}\n"
                        f"Respaldo anterior: {payload['backup'] or 'No existía'}\n\n"
                        'No se modificó el SDB. Pulsa «Comparar SOLIDWORKS con SAP2000».')
                elif kind=='link':
                    try:
                        associations.remember(self.source.get(),self.sdb.get())
                        associations.save_baseline(self.source.get())
                    except Exception as exc:
                        messagebox.showwarning('Asociación incompleta',str(exc),parent=self.root)
                    self._refresh_link_button()
                    self.root.after(120, lambda:self._save_structure(automatic=True))
                    self.summary.set(f"Vinculación inicial: {payload['frames']} barras, {payload['nodes']} nudos.")
                    messagebox.showinfo('Vinculación creada',payload['link'])
                elif kind=='compare':
                    try: current_stamp=Path(self.source.get().strip()).stat().st_mtime_ns
                    except OSError: current_stamp=None
                    try: current_sdb_stamp=Path(self.sdb.get().strip()).stat().st_mtime_ns
                    except OSError: current_sdb_stamp=None
                    if (self.running_source_stamp!=current_stamp or
                            self.running_sdb_stamp!=current_sdb_stamp or
                            self.running_input_signature!=self._input_signature()):
                        self._comparison_action=None
                        self._clear_preview()
                        self._sync_state('outdated','DESACTUALIZADO · Se guardó el SLDPRT/SDB o cambió la configuración durante la comparación. Vuelve a comparar.')
                        self.log('Se descartó la comparación: se modificó el SLDPRT, el SDB o la configuración durante su lectura.')
                    else:
                        action=self._comparison_action or 'verify'
                        self._comparison_action=None
                        self._decorate_profile_changes(payload)
                        self.preview=payload
                        self.source_changed=False
                        self.sdb_changed=False
                        self.verified={
                            'source':payload.get('source',self.source.get()),
                            'sdb':payload.get('sdb',self.sdb.get()),
                            'source_stamp':ps.stamp(Path(self.source.get())),
                            'sdb_stamp':ps.stamp(Path(self.sdb.get())),
                            'link_sha256':payload.get('manifest_sha256'),
                            'sap_geometry':payload.get('sap_geometry'),
                            'pending':bool(payload.get('can_apply') or payload.get('moves') or
                                           payload.get('new_bars') or payload.get('removed_bars') or
                                           payload.get('changes')),
                            'blocked':bool(payload.get('blocked_reason')),
                        }
                        self._render_compare(payload)
                        self._refresh_dashboard()
                        # Una comparación válida actualiza ambos archivos: el
                        # vínculo geométrico permanece intacto; la estructura
                        # se guarda en .structdata.json en otro trabajo STA.
                        if payload.get('blocked_reason'):
                            self._sync_state('blocked','BLOQUEADO · Revisa los conflictos en la vista previa.')
                        elif payload.get('can_apply'):
                            suffix=(f" · {payload['profile_changes']} perfil(es) actualizados en SAP2000."
                                    if payload.get('profile_changes') else '')
                            if action=='sync':
                                self._sync_state('pending','CAMBIOS DETECTADOS · Se aplicarán según las reglas de seguridad.'+suffix)
                                self.root.after(50,self._apply)
                            else:
                                self._sync_state('pending','DIFERENCIAS DETECTADAS · Revisa la tabla. No se ha modificado el SDB.'+suffix)
                        elif payload.get('profile_changes'):
                            self._sync_state('current',
                                f"PERFILES SAP2000 ACTUALIZADOS · {payload['profile_changes']} cambios detectados. "
                                'La geometría está al día; no es necesario sincronizar.')
                        else:
                            self._sync_state('current','GEOMETRÍA COINCIDENTE · No hay cambios geométricos pendientes.')
                        if action=='verify':
                            # Lectura de propiedades en la misma verificación, sin alterar el SDB.
                            self.root.after(80,lambda:self._save_structure(automatic=True))
                elif kind=='apply':
                    try:
                        associations.remember(self.source.get(),payload['path'])
                        associations.save_baseline(self.source.get())
                    except Exception as exc:
                        messagebox.showwarning('Recuperación CAD no actualizada',str(exc),parent=self.root)
                    self._clear_preview()
                    self.sdb.set(payload['path'])
                    self.sap_status.set('SDB actualizado: '+Path(payload['path']).name)
                    # Tras aplicar: consultar de nuevo SAP2000 y el nuevo
                    # .cadlink.json en otro trabajo COM de solo lectura.
                    self.show_all.set(True)
                    self.only_changes.set(False)
                    self.summary.set('SDB principal actualizado. Pulsa «Leer modelo SAP2000» para consultar las propiedades vigentes.')
                    self.structural_view_path=None
                    self._clear_model_tables('SDB modificado · Vuelve a leer el modelo para ver sus propiedades vigentes.')
                    self._sync_state('pending','RECARGANDO · Releyendo el SDB actualizado en SAP2000...')
                    messagebox.showinfo('Actualización geométrica completada',
                        f"Se crearon {payload['added']} barras y se eliminaron {payload['removed']}.\n"
                        f"Se movieron {payload['moves']} nudos.\n"
                        f"Nudos preservados sin barras: {payload.get('orphans', 0)}\n\n"
                        f"Grid: {payload.get('grid', {}).get('changed', 0)} ordenadas ajustadas.\n"
                        f"SDB actualizado: {payload['path']}\n"
                        f"Respaldo: {payload['backup']}\n"
                        f"Informe: {payload.get('audit', 'No disponible')}\n\n"
                        'Verifica perfiles, cargas, apoyos y resultados antes de analizar.')
                    self.log('Sincronización guardada. Recargando el modelo activo en la GUI...')
                    # No volver a sincronizar automáticamente tras publicar.
                    self.progress_label.set('Sincronización completada · respaldo disponible')
                elif kind in ('struct','struct_auto'):
                    self.log('Inventario SAP2000 guardado en ' + payload['path'])
                    if payload['critical']:
                        self.log(f"AVISO: {payload['critical']} campos críticos no se leyeron. "
                                 'El archivo NO es un respaldo estructural completo.')
                    if (kind in ('struct','struct_auto') and
                            Path(str(payload.get('sdb',self.sdb.get().strip()))).resolve()==Path(self.sdb.get().strip()).resolve() and
                            payload.get('sdb_stamp')==ps.stamp(Path(self.sdb.get().strip()))):
                        self.structural_view_path=self.sdb.get().strip()
                        self.structural_view.set(structural.format_model_summary(payload))
                        self._populate_model_tables()
                        self.model_tabs.select(self.frames_page)
                        self.progress_label.set('Modelo SAP2000 leído · no se modificó el SDB')
                elif kind=='highlight':
                    self.log(f'{payload.get("selected",0)} Frames resaltados en SAP2000.')
                elif kind=='create':
                    messagebox.showinfo('SDB creado',f'{payload[0]} nudos, {payload[1]} barras.')
                self._buttons()
                self._refresh_dashboard()
        except queue.Empty:pass
        if self.busy and self.started_at is not None:
            label=self.progress_label.get().split(' · ')
            # El contador de tiempo no representa un porcentaje inventado.
            if label and label[-1].endswith(' s'):
                label.pop()
            self.progress_label.set(' · '.join(label+[f'{int(time.monotonic()-self.started_at)} s']))
        if self.root.winfo_exists():self._poll_job=self.root.after(130,self._poll)

    def _decorate_profile_changes(self, payload):
        """Registro local de perfiles SAP2000; no escribe el modelo ni su vínculo.

        Una comparación completa se convierte en la nueva línea base DESPUÉS de
        calcular las diferencias con la anterior. Errores de lectura no borran
        la línea base previa, ni permiten inventar perfiles.
        """
        try:
            result=ph.update_history(payload['sdb'], payload['manifest_sha256'],
                                     payload.get('frame_sections',{}),payload['frames'])
        except (OSError, ValueError, TypeError) as exc:
            result={'profiles':{},'changed_count':0,'valid':False,
                    'reason':'No se pudo guardar historial de perfiles: '+str(exc)}
        payload['profiles_diff']=result['profiles']
        payload['profile_changes']=result['changed_count']
        payload['profile_history_valid']=result['valid']
        if not result['valid']:
            self.log('AVISO: '+result['reason']+' No se alteró el historial anterior.')
        elif result.get('baseline_created'):
            self.log('Perfiles SAP2000: primera comparación registrada como referencia; '
                     'las próximas comparaciones detectarán modificaciones.')
        elif result['changed_count']:
            self.log(f"Perfiles SAP2000: {result['changed_count']} cambios frente a la comparación anterior. ")
        else:
            self.log('Perfiles SAP2000: sin modificaciones frente a la comparación anterior.')

    def _render_compare(self,p):
        self._hide_cp_tooltip()
        # Inventario completo por defecto; cada Frame existente aparece UNA sola vez.
        # Las nuevas líneas se muestran aparte con su ID de SW.
        selected=self.table.selection()
        selected_frames={self.table.item(i,'values')[1] for i in selected if self.table.item(i,'values')}
        for row in self.table.get_children():self.table.delete(row)
        changes={c['frame']:c for c in p['changes']}
        removed={c['frame']:c for c in p['removed_bars']}
        inventory={x['frame']:x for x in p.get('inventory',[])}
        counter={'modified':0,'added':0,'removed':0,'unchanged':0,'profile_changed':0}
        profile_diffs=p.get('profiles_diff',{})
        def profile_values(frame,current):
            delta=profile_diffs.get(frame)
            if delta is not None:
                return delta['current'],delta['status'],delta['changed']
            return current,('No leído' if current in ('No leído','?') else 'Sin historial'),False
        def visual_values(frame):
            item=inventory.get(frame)
            if not item:return ('No leído',)*6
            return (fv.short_axes(item.get('local_axes_detail')),
                    *fv.insertion_components(item.get('insertion_point')),
                    fv.short_offsets(item.get('insertion_point')))
        def add_row(values,status):
            counter[status]+=1
            return self.table.insert('','end',values=values,tags=(status,))
        for frame, item in inventory.items():
            changed=changes.get(frame)
            gone=removed.get(frame)
            before=f"{item['length_m']:.3f} m"
            now_prof,prof_state,prof_modified=profile_values(frame,item['section'])
            extra=visual_values(frame)
            if gone:
                add_row((item['sw'],frame,'Eliminar',before,'—',now_prof,prof_state,*extra),'removed')
            elif changed:
                add_row((item['sw'],frame,changed['kind'],
                         f"{changed['before_m']:.3f} m", f"{changed['after_m']:.3f} m",
                         now_prof,prof_state,*extra),'modified')
            elif self.show_all.get() or prof_modified:
                add_row((item['sw'],frame,'Sin cambios',before,before,now_prof,prof_state,*extra),
                        'profile_changed' if prof_modified else 'unchanged')
        # Si el modelo SAP y manifiesto no coinciden, mostrar también los cambios
        # sin inventario en lugar de esconderlos.
        for frame,changed in changes.items():
            if frame not in inventory:
                now_prof,prof_state,_=profile_values(frame,changed['section'])
                add_row(('',frame,changed['kind'],
                         f"{changed['before_m']:.3f} m",f"{changed['after_m']:.3f} m",
                         now_prof,prof_state,*visual_values(frame)),'modified')
        for frame,gone in removed.items():
            if frame not in inventory:
                now_prof,prof_state,_=profile_values(frame,gone['section'])
                add_row((ids.short_id(gone['key']),frame,'Eliminar','—','—',
                         now_prof,prof_state,*visual_values(frame)),'removed')
        for new in p['new_bars']:
            add_row((new['label'],'(nuevo)','Añadir','—',
                    f"{new['length_m']:.3f} m",'None','Por crear',*('—',)*6),'added')
        if selected_frames:
            restored=[row for row in self.table.get_children()
                      if self.table.item(row,'values')[1] in selected_frames]
            if restored:self.table.selection_set(restored)
        total_unchanged=sum(1 for frame in inventory if frame not in changes and frame not in removed)
        d=p['delta'];self.old_options={f"{i['frame']} · {i['label']}":i['key'] for i in d['missing']}
        self.new_options={i['label']:i['key'] for i in d['extra']}
        self.old_combo.configure(values=list(self.old_options));self.new_combo.configure(values=list(self.new_options))
        msg=(f"{p['frames']} barras · {p['nodes']} nudos  |  "
             f"{counter['modified']} modificadas · {counter['added']} nuevas · "
             f"{counter['removed']} eliminadas · {p['moves']} nudos desplazados")
        if p.get('profile_changes'):
            msg+=f" · {p['profile_changes']} perfiles con cambios"
        if p.get('orphan_points'):
            msg+=f" · {len(p['orphan_points'])} nudos protegidos"
        if p['blocked_reason']:
            msg+=' · BLOQUEADO: '+str(p['blocked_reason'])
        if p.get('visual_warnings'):
            for issue in p['visual_warnings'][:8]:
                self.log('AVISO: '+issue['campo']+': '+issue['motivo'])
        if not p.get('profile_history_valid',True):
            self.log('AVISO: historial de perfiles incompleto o no disponible.')
        for warning in p.get('warnings',[]):
            self.log('AVISO: '+str(warning))
        if not p['can_apply'] and not p['blocked_reason']:
            msg+=' · Sin cambios pendientes'
        self.summary.set(msg);self._buttons()
        self._schedule_column_fit()

    def _watch(self):
        try:
            path=self.source.get().strip()
            if path!=self.last_source:
                self.last_source=path
                self.last_stamp=Path(path).stat().st_mtime_ns if path and Path(path).is_file() else None
            elif self.auto_watch.get() and path and Path(path).is_file():
                now=Path(path).stat().st_mtime_ns
                if self.last_stamp is not None and now!=self.last_stamp:
                    self._clear_preview()
                    self.source_changed=True
                    self._sync_state('outdated','DESACTUALIZADO · SOLIDWORKS MODIFICADO. Revisa el croquis antes de actualizar SAP2000.')
                    self.log('Guardado de SLDPRT detectado. Comparar antes de sincronizar.')
                self.last_stamp=now
            sdb_path=self.sdb.get().strip()
            if sdb_path!=self.last_sdb_path:
                self.last_sdb_path=sdb_path
                self.last_sdb_stamp=(Path(sdb_path).stat().st_mtime_ns
                                     if sdb_path and Path(sdb_path).is_file() else None)
            elif self.auto_watch.get() and sdb_path and Path(sdb_path).is_file():
                now=Path(sdb_path).stat().st_mtime_ns
                if self.last_sdb_stamp is not None and now!=self.last_sdb_stamp:
                    # Mantener la tabla como referencia visual, pero impedir
                    # sincronizar con una comparación que podría estar obsoleta.
                    self.preview=None
                    self.verified=None
                    self.sdb_changed=True
                    self.structural_view.set('SDB modificado · Pulsa «Leer modelo SAP2000» para leer las propiedades vigentes.')
                    self.structural_view_path=None
                    if hasattr(self,'b_apply'):self.b_apply.configure(state='disabled')
                    self._sync_state('outdated','SAP2000 ACTUALIZADO · Se guardó el SDB. '
                                     'Los perfiles mostrados podrían estar desactualizados. Vuelve a comparar.')
                    self.summary.set('Asignaciones SAP2000 por verificar. La tabla mantiene la última lectura; '
                                     'pulsa «Comparar SOLIDWORKS con SAP2000» para actualizarla.')
                    self.log('Guardado de SDB detectado. Lectura previa obsoleta; no se modificó el modelo.')
                    self._buttons()
                self.last_sdb_stamp=now
        except OSError:pass
        self._refresh_dashboard()
        if self.root.winfo_exists():self._watch_job=self.root.after(1800,self._watch)

    def _on_window_destroyed(self, event):
        if event.widget is self.root:
            self._cancel_ui_timers()

    def _cancel_ui_timers(self):
        for name in ('_poll_job','_watch_job','_autosize_job','_tip_job'):
            job=getattr(self,name,None)
            if job is None:continue
            try:self.root.after_cancel(job)
            except tk.TclError:pass
            setattr(self,name,None)

    def _close(self):
        if self.busy:
            messagebox.showwarning('Operación en curso','No cierres el conversor durante la operación COM.');return
        self._save_config()
        self._cancel_ui_timers()
        self.root.destroy()
    def _copy_log(self):
        self.root.clipboard_clear();self.root.clipboard_append(self.console.get('1.0','end-1c'))
    def log(self,txt):
        self.console.insert('end',str(txt)+'\n');self.console.see('end')


def main():
    root=tk.Tk();Window(root);root.mainloop()

if __name__=='__main__':main()
