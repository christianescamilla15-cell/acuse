"""Acuse como servicio: la misma tesis de la demo, con procesos que se pueden morir.

La demo (``acuse.api``) corre en un solo proceso con canales simulados. Aquí el mismo modelo —los mismos estados,
el mismo ruteo, las mismas cifras— reparte el trabajo entre procesos distintos sobre PostgreSQL:

    api          acepta trabajos y recibe acuses                     (varias réplicas)
    despachador  saca lo pendiente y lo manda a su receptor por HTTP (uno por canal, varias réplicas)
    migrar       lleva el esquema a la versión que este código espera

    python -m acuse.servicio api | despachador | migrar

Lo que se promete, y ``laboratorio/`` comprueba tirando procesos a media carga: **lo que se aceptó llega una vez y
con su importe, o hay una alarma que lo dice**. Decisiones en docs/adr/0007 a 0010.
"""
