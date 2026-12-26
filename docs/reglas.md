# Reglas de negocio → pruebas

Ésta es la compuerta de calidad de Acuse (más que el % de cobertura): cada regla del dominio tiene al menos una
prueba que falla si la regla se rompe. Las referencias son `archivo::prueba` desde la raíz del repo.
`tests/test_reglas_doc.py` (corre en el CI) verifica que cada prueba citada exista y no esté marcada para saltarse,
que ninguna regla se quede sin prueba y que **ninguna prueba quede sin regla**.

La persistencia del tablero es SQLite (en memoria por omisión, en archivo con `ACUSE_BD`): sus pruebas de integración
abren un archivo de verdad, no un contenedor ([ADR 0006](adr/0006-sqlite-como-persistencia.md)). La del servicio es
PostgreSQL: lo que depende de varias conexiones a la vez se prueba contra uno de verdad, que el CI levanta
([ADR 0007](adr/0007-postgresql-y-bandeja-de-salida.md)). Para agregar una regla: escribe la prueba primero, agrégala a
la tabla y corre `pytest`.

## 1. Estados de la entrega · `acuse/modelo.py`, `acuse/estados.py`

| # | Regla | Pruebas |
|---|---|---|
| E1 | Sólo ACUSADO cuenta como entregado; ENVIADO no | `tests/test_maquina_estados.py::test_solo_acusado_cuenta_como_entregado`, `tests/test_orquestador.py::test_canal_asincrono_deja_enviado_y_no_entregado` |
| E2 | ENVIADO es trabajo abierto (con PENDIENTE); SIN_ACUSE, FALLIDO y RECHAZADO son problemas con nombre | `tests/test_maquina_estados.py::test_enviado_es_trabajo_abierto_y_los_problemas_tienen_nombre` |
| E3 | La tabla (estado, evento) → estado del código es exactamente la del negocio: 19 transiciones válidas | `tests/test_maquina_estados.py::test_la_tabla_del_codigo_es_exactamente_la_del_negocio`, `tests/test_maquina_estados.py::test_transicion_valida` |
| E4 | Las 17 transiciones inválidas lanzan `TransicionInvalida` con estado, evento y los eventos válidos | `tests/test_maquina_estados.py::test_transicion_invalida_se_rechaza_con_motivo` |
| E5 | ACUSADO es terminal, nadie vuelve a PENDIENTE y todo estado es alcanzable | `tests/test_maquina_estados.py::test_acusado_es_el_unico_estado_terminal`, `tests/test_maquina_estados.py::test_nadie_vuelve_a_pendiente_y_todo_estado_es_alcanzable` |
| E6 | Se acusa lo ENVIADO, y también lo FALLIDO: que no se oyera la respuesta no quiere decir que no llegó ([ADR 0012](adr/0012-a-que-acuse-se-le-cree.md)). Sobre SIN_ACUSE queda `acuse_tardio` (el incumplimiento no se borra), sobre el resto `acuse_ignorado` | `tests/test_maquina_estados.py::test_el_acuse_del_receptor_entrega_lo_enviado_y_tambien_lo_que_creiamos_fallido`, `tests/test_maquina_estados.py::test_el_acuse_del_receptor_no_mueve_lo_que_no_salio_ni_lo_vencido`, `tests/test_orquestador.py::test_registrar_acuse_pasa_enviado_a_acusado` |
| E7 | Sólo vence lo ENVIADO | `tests/test_maquina_estados.py::test_el_vencimiento_solo_mueve_lo_que_esta_enviado`, `tests/test_bordes_fechas.py::test_solo_una_entrega_enviado_puede_vencer` |
| E8 | Lo vivo (ENVIADO, ACUSADO) no se reenvía; lo despachable (PENDIENTE, FALLIDO, RECHAZADO, SIN_ACUSE) se reintenta sobre la MISMA entrega | `tests/test_maquina_estados.py::test_enviado_y_acusado_no_se_despachan_de_nuevo`, `tests/test_maquina_estados.py::test_lo_vivo_no_se_reenvia`, `tests/test_maquina_estados.py::test_lo_despachable_se_reintenta_sobre_la_misma_entrega`, `tests/test_orquestador.py::test_reintento_de_una_fallida_reusa_la_misma_entrega` |
| E9 | Hay brecha sólo cuando algo excedió su plazo | `tests/test_maquina_estados.py::test_hay_brecha_solo_cuando_algo_excedio_su_plazo` |

## 2. Fechas y zonas horarias · `acuse.modelo.a_utc`, `Entrega.vencida`

| # | Regla | Pruebas |
|---|---|---|
| T1 | El plazo se mide en tiempo absoluto (UTC), también la madrugada del cambio de horario (defecto corregido en la semana 3) | `tests/test_bordes_fechas.py::test_el_plazo_se_mide_en_tiempo_absoluto_aun_con_cambio_de_horario`, `tests/test_bordes_fechas.py::test_el_conciliador_marca_vencidas_en_tiempo_absoluto_con_reloj_local` |
| T2 | Vence sólo con MÁS del plazo transcurrido; en el límite exacto, no | `tests/test_bordes_fechas.py::test_el_limite_del_plazo_es_estricto`, `tests/test_conciliador.py::test_dentro_del_plazo_no_se_marca_nada` |
| T3 | Sin fecha de envío no hay vencimiento | `tests/test_bordes_fechas.py::test_sin_fecha_de_envio_no_vence` |
| T4 | Una fecha sin zona no se adivina: es un error en el dominio y en el conciliador | `tests/test_bordes_fechas.py::test_una_fecha_sin_zona_no_se_adivina`, `tests/test_bordes_fechas.py::test_el_conciliador_rechaza_un_momento_sin_zona` |
| T5 | Pasar a UTC conserva el instante | `tests/test_bordes_fechas.py::test_a_utc_conserva_el_instante` |

## 3. Ruteo explícito · `acuse/ruteo.py` ([ADR 0003](adr/0003-ruteo-explicito.md))

| # | Regla | Pruebas |
|---|---|---|
| R1 | Gana la regla de menor prioridad, sin importar el orden declarado | `tests/test_ruteo.py::test_gana_la_menor_prioridad_sin_importar_el_orden_declarado` |
| R2 | Con la misma prioridad y condiciones distintas decide el orden declarado | `tests/test_ruteo.py::test_con_la_misma_prioridad_y_condiciones_distintas_decide_el_orden_declarado` |
| R3 | Misma condición y misma prioridad es un error al construir el enrutador; con prioridad distinta no | `tests/test_ruteo.py::test_dos_reglas_con_la_misma_condicion_y_prioridad_son_un_error_al_construir`, `tests/test_ruteo.py::test_la_misma_condicion_con_prioridad_distinta_no_es_ambigua` |
| R4 | Las condiciones casan por igualdad exacta; un atributo ausente no cae en un canal cualquiera | `tests/test_ruteo.py::test_las_condiciones_casan_por_igualdad_exacta`, `tests/test_orquestador.py::test_atributo_faltante_no_cae_en_un_canal_cualquiera` |
| R5 | Una condición de varios atributos exige todos | `tests/test_ruteo.py::test_una_condicion_de_varios_atributos_exige_todos` |
| R6 | Una regla sin condición es legal sólo como elección explícita: con nombre, prioridad y en la explicación | `tests/test_ruteo.py::test_una_regla_sin_condicion_es_legal_explicita_y_se_explica` |
| R7 | Toda decisión explica qué regla casó, con qué prioridad y qué atributos | `tests/test_ruteo.py::test_la_explicacion_dice_que_regla_con_que_prioridad_y_que_atributos` |
| R8 | Sin ruta no hay canal por omisión: `SinRutaAplicable` con el diagnóstico completo y la entrega RECHAZADO con canal nulo | `tests/test_ruteo.py::test_sin_ruta_el_error_carga_el_diagnostico_completo`, `tests/test_orquestador.py::test_trabajo_sin_regla_queda_rechazado_con_motivo`, `tests/test_api.py::test_los_trabajos_sin_ruta_quedan_rechazados_y_sin_canal` |

## 4. Canales · `acuse/canales/`

| # | Regla | Pruebas |
|---|---|---|
| C1 | Un acuse exige actor y envío aceptado; un rechazo exige motivo | `tests/test_canales.py::test_un_acuse_sin_actor_no_es_un_acuse`, `tests/test_canales_bordes.py::test_un_resultado_imposible_no_se_puede_construir` |
| C2 | Un canal asíncrono no puede declarar acuse inmediato: se le rechaza el acuse, no el envío | `tests/test_canales.py::test_un_canal_asincrono_no_puede_declarar_acuse_inmediato`, `tests/test_canales.py::test_enviar_por_valida_el_invariante_del_acuse`, `tests/test_orquestador.py::test_a_un_canal_asincrono_que_dice_haber_acusado_se_le_rechaza_el_acuse` |
| C3 | El registro valida el contrato (nombre, modo, plazo entero positivo, `enviar`) antes de que alguien dependa del canal | `tests/test_canales_bordes.py::test_registrar_valida_el_contrato_antes_de_que_alguien_dependa_del_canal` |
| C4 | Nada se sustituye en silencio: un duplicado falla salvo `reemplazar=True` y un canal no registrado falla con la lista de los que hay | `tests/test_canales.py::test_registro_da_de_alta_y_resuelve_por_nombre`, `tests/test_canales_bordes.py::test_reemplazar_un_canal_solo_es_posible_si_se_pide`, `tests/test_canales_bordes.py::test_pedir_un_canal_no_registrado_dice_cuales_hay` |
| C5 | Los canales no se construyen con parámetros imposibles (tasa fuera de [0, 1], plazo ≤ 0) | `tests/test_canales_bordes.py::test_los_canales_no_se_construyen_con_parametros_imposibles` |
| C6 | Síncrono: acusa en la llamada con actor; receptor caído o rechazo de contenido no se aceptan y dicen por qué; el rechazo es determinista | `tests/test_canales.py::test_sincrono_acusa_de_inmediato`, `tests/test_canales.py::test_sincrono_receptor_caido_no_acepta`, `tests/test_canales.py::test_sincrono_rechazo_es_determinista_sin_azar`, `tests/test_canales.py::test_sincrono_rechazo_total_no_acepta_nada` |
| C7 | Asíncrono: depositar siempre se acepta y nunca acusa; lo depositado queda pendiente hasta que alguien lo lea | `tests/test_canales.py::test_asincrono_nunca_acusa_al_enviar`, `tests/test_canales.py::test_asincrono_lo_depositado_queda_pendiente_hasta_consumir`, `tests/test_canales.py::test_asincrono_sin_consumidor_la_pila_crece_en_silencio` |
| C8 | Consumir es FIFO, por partes y no re-acusa; `n` negativo es un error y un buzón vacío no inventa nada | `tests/test_canales.py::test_asincrono_consumir_devuelve_las_referencias_en_orden_y_por_partes`, `tests/test_canales_bordes.py::test_consumir_cero_o_negativo_en_el_asincrono`, `tests/test_canales_bordes.py::test_consumir_un_buzon_vacio_no_inventa_nada` |
| C9 | Por lote: un objeto por lote, lotes separados y cada referencia una sola vez | `tests/test_canales.py::test_lote_agrupa_tres_trabajos_en_un_solo_objeto`, `tests/test_canales.py::test_lote_separa_lotes_distintos`, `tests/test_canales_bordes.py::test_la_misma_referencia_dos_veces_en_un_lote_viaja_una_sola_vez` |
| C10 | Sin lote declarado el envío se rechaza: no se inventa un lote (la llave del lote es configurable y explícita) | `tests/test_canales.py::test_lote_sin_lote_se_rechaza_en_vez_de_inventar_uno`, `tests/test_canales_bordes.py::test_un_lote_vacio_o_que_no_es_texto_se_rechaza_en_voz_alta`, `tests/test_canales_bordes.py::test_el_lote_puede_viajar_en_otra_llave_declarada` |
| C11 | Consumir un lote acusa todas sus referencias una sola vez; un lote consumido no se reabre; uno desconocido es error; leer no altera | `tests/test_canales.py::test_lote_consumir_lote_acusa_todas_sus_referencias`, `tests/test_canales.py::test_lote_ya_consumido_no_se_reabre_en_silencio`, `tests/test_cifras_control.py::test_leer_los_registros_del_lote_no_lo_altera_ni_inventa_lotes`, `tests/test_canales_bordes.py::test_leer_los_registros_devuelve_copias` |

## 5. Orquestador · `acuse/orquestador.py`

| # | Regla | Pruebas |
|---|---|---|
| O1 | Síncrono aceptado → ACUSADO con actor y hora del acuse | `tests/test_orquestador.py::test_canal_sincrono_deja_acusado` |
| O2 | Asíncrono aceptado → ENVIADO: aceptado por el canal no es recibido | `tests/test_orquestador.py::test_canal_asincrono_deja_enviado_y_no_entregado` |
| O3 | Un canal no registrado, que revienta o que no acepta deja FALLIDO con motivo y sin actor | `tests/test_orquestador.py::test_canal_resuelto_pero_no_registrado_es_fallido`, `tests/test_orquestador.py::test_canal_que_revienta_deja_fallido_no_hueco`, `tests/test_orquestador.py::test_canal_que_no_acepta_deja_fallido`, `tests/test_orquestador_bordes.py::test_un_canal_sincrono_que_no_acepta_deja_fallido_sin_actor` |
| O4 | Cada canal impone su plazo de acuse; si no es un entero positivo rige el del orquestador | `tests/test_orquestador_bordes.py::test_cada_canal_impone_su_plazo_y_si_no_es_valido_rige_el_del_orquestador` |
| O5 | Una corrida sin insumo es SIN_INSUMO, nunca EXITOSA | `tests/test_orquestador.py::test_lista_vacia_es_sin_insumo_no_exitosa`, `tests/test_api.py::test_corrida_vacia_produce_una_corrida_sin_insumo`, `tests/test_api_bordes.py::test_corrida_con_cero_trabajos_es_sin_insumo` |
| O6 | EXITOSA sólo con algo procesado y sin problemas; CON_PROBLEMAS con rechazados o fallidos; sólo duplicados es SIN_INSUMO | `tests/test_orquestador_bordes.py::test_el_desenlace_de_la_corrida`, `tests/test_orquestador.py::test_procesar_dos_veces_no_duplica`, `tests/test_orquestador_bordes.py::test_una_corrida_exitosa_con_duplicados_lo_dice_en_su_detalle` |
| O7 | Una corrida que revienta queda FALLIDA, se revierte completa y el error no se traga | `tests/test_orquestador.py::test_una_corrida_que_revienta_deja_rastro_y_no_se_traga_el_error` |
| O8 | Sin actor no hay acuse; el actor se guarda sin espacios alrededor | `tests/test_orquestador.py::test_registrar_acuse_sin_actor_lanza_valueerror`, `tests/test_orquestador_bordes.py::test_sin_actor_no_hay_acuse_aunque_la_lista_este_vacia`, `tests/test_orquestador_bordes.py::test_el_actor_del_acuse_se_guarda_sin_espacios_alrededor` |
| O9 | `registrar_acuse` cuenta lo marcado, no lo pedido; un acuse de algo que nadie envió queda en la bitácora; la lista vacía no toca nada | `tests/test_orquestador.py::test_acuse_de_referencia_desconocida_no_inventa_entregas`, `tests/test_orquestador_bordes.py::test_acusar_una_lista_vacia_no_toca_nada`, `tests/test_persistencia_sqlite.py::test_un_acuse_sin_entrega_queda_en_la_bitacora_sin_llave_foranea_rota` |
| O10 | La bitácora es append-only y conserva la secuencia completa con su actor | `tests/test_orquestador.py::test_la_bitacora_conserva_la_secuencia_completa`, `tests/test_api_bordes.py::test_la_bitacora_de_una_entrega_y_el_limite_de_eventos`, `tests/test_orquestador_bordes.py::test_marcar_vencidas_deja_constancia_del_conciliador_como_actor` |

## 6. Reenvío idempotente

| # | Regla | Pruebas |
|---|---|---|
| I1 | Misma clave, misma entrega: reenviar en otra corrida no duplica filas ni envíos | `tests/test_orquestador.py::test_procesar_dos_veces_no_duplica`, `tests/test_reenvio_idempotente.py::test_reenviar_en_otra_corrida_lo_que_esta_vivo_no_lo_vuelve_a_enviar` |
| I2 | Un trabajo repetido en la MISMA corrida se procesa una vez, cualquiera que sea su desenlace (defecto corregido en la semana 3) | `tests/test_reenvio_idempotente.py::test_el_mismo_trabajo_dos_veces_en_una_corrida_se_procesa_una_vez` |
| I3 | El lote sembrado dos veces por los canales reales no duplica nada: resumen, brechas, buzones y lote idénticos | `tests/test_reenvio_idempotente.py::test_el_lote_sembrado_dos_veces_no_duplica_nada` |
| I4 | Reenviar lo acusado no lo reabre; acusar dos veces no cuenta dos ni cambia al autor ni la hora | `tests/test_reenvio_idempotente.py::test_reenviar_despues_del_acuse_no_lo_reabre`, `tests/test_reenvio_idempotente.py::test_acusar_dos_veces_no_cuenta_dos_ni_cambia_al_autor`, `tests/test_api_bordes.py::test_consumir_dos_veces_no_inventa_acuses` |
| I5 | La clave es trabajo + referencia; el acuse del receptor es por referencia | `tests/test_reenvio_idempotente.py::test_la_clave_es_trabajo_mas_referencia_y_el_acuse_es_por_referencia` |
| I6 | La base impide dos entregas con la misma clave aunque la aplicación se equivoque | `tests/test_persistencia_sqlite.py::test_la_base_impide_dos_entregas_con_la_misma_clave` |
| I7 | Los folios nuevos no reusan los anteriores (ni en memoria ni tras reiniciar sobre archivo) | `tests/test_api_bordes.py::test_corrida_con_trabajos_sin_ruta_queda_con_problemas_y_no_reusa_folios`, `tests/test_persistencia_sqlite.py::test_con_archivo_la_api_conserva_el_historico_y_no_reusa_folios` |

## 7. Conciliador: brecha de acuse · `acuse/conciliador.py`

| # | Regla | Pruebas |
|---|---|---|
| K1 | La brecha se mide por canal y no se promedia; crece mientras nadie consuma | `tests/test_conciliador.py::test_la_brecha_separa_los_canales`, `tests/test_conciliador.py::test_sin_consumir_la_brecha_crece` |
| K2 | Marcar vencidas es idempotente y no altera la brecha: mirar el problema no lo resuelve | `tests/test_conciliador.py::test_marcar_vencidas_es_idempotente_y_no_borra_la_brecha`, `tests/test_api.py::test_vencer_nombra_el_incumplimiento_pero_no_borra_la_brecha` |
| K3 | La antigüedad se mide desde el envío más viejo sin acuse, incluido lo ya marcado SIN_ACUSE; todo acusado es brecha cero | `tests/test_orquestador_bordes.py::test_la_antiguedad_de_la_brecha_cuenta_tambien_lo_ya_marcado_sin_acuse`, `tests/test_orquestador_bordes.py::test_un_canal_con_todo_acusado_no_tiene_brecha` |
| K4 | Sólo el acuse del receptor cierra la brecha, y exactamente por lo leído | `tests/test_conciliador.py::test_el_acuse_si_cierra_la_brecha`, `tests/test_api.py::test_consumir_reduce_la_brecha_y_solo_por_lo_leido` |
| K5 | Vencer pasa a SIN_ACUSE con el plazo y el exceso escritos | `tests/test_conciliador.py::test_marcar_vencidas_mueve_a_sin_acuse` |
| K6 | El resumen publica los DOS números (según el emisor y confirmado) y todos los estados, aun en cero | `tests/test_conciliador.py::test_resumen_distingue_segun_emisor_de_confirmado`, `tests/test_conciliador.py::test_el_resumen_deja_de_mentir_cuando_hay_acuse`, `tests/test_orquestador_bordes.py::test_en_una_base_vacia_no_hay_brechas_y_el_resumen_lista_todos_los_estados_en_cero`, `tests/test_api.py::test_resumen_publica_los_dos_numeros_y_la_diferencia` |
| K7 | Vencer no mejora la cifra confirmada | `tests/test_conciliador.py::test_vencer_no_mejora_el_numero_confirmado` |
| K8 | Lo rechazado no se esconde: no está en ningún canal, sí en el resumen | `tests/test_conciliador.py::test_los_rechazados_no_se_esconden_en_ningun_canal` |

## 8. Cifras control por lote · `acuse/cifras.py` ([ADR 0005](adr/0005-cifras-control-y-oraculo-independiente.md))

Especificación (la implementan, por separado, `acuse/cifras.py` y el oráculo `tests/golden/generar_golden.py`):
importe a centavos con mitad hacia arriba (el empate se aleja del cero; el cero no lleva signo); fila =
SHA-256 del JSON canónico `[referencia, "importe a 2 decimales", moneda]` (UTF-8, sin espacios, sin escapar
no-ASCII); lote = SHA-256 de los hashes de fila ordenados por referencia y unidos con `\n`; suma = suma de los
importes ya redondeados.

| # | Regla | Pruebas |
|---|---|---|
| M1 | El importe es Decimal redondeado a centavos mitad hacia arriba; el cero no lleva signo | `tests/test_bordes_importes.py::test_el_importe_se_redondea_a_centavos_mitad_hacia_arriba` |
| M2 | Lo que no es una cantidad exacta se rechaza: float, booleano, separadores de miles, notación científica en texto, no finito, fuera de rango | `tests/test_bordes_importes.py::test_lo_que_no_es_una_cantidad_exacta_se_rechaza` |
| M3 | La suma del lote es la suma de las filas ya redondeadas; conteo y suma salen juntos | `tests/test_bordes_importes.py::test_la_suma_del_lote_es_la_suma_de_las_filas_redondeadas`, `tests/test_cifras_control.py::test_conteo_suma_y_hash_del_lote` |
| M4 | Hash por fila sobre JSON canónico: igual al centavo da el mismo hash, cualquier campo lo cambia y un separador en la referencia no provoca colisión | `tests/test_bordes_importes.py::test_importes_iguales_al_centavo_dan_el_mismo_hash`, `tests/test_bordes_importes.py::test_cambiar_cualquier_campo_cambia_el_hash_de_la_fila`, `tests/test_bordes_importes.py::test_el_hash_de_fila_no_se_confunde_con_separadores_en_la_referencia` |
| M5 | La llave estable es la referencia: ni el orden de llegada ni el UUID de la entrega cambian las cifras | `tests/test_cifras_control.py::test_el_orden_de_llegada_no_cambia_las_cifras`, `tests/test_cifras_control.py::test_las_cifras_no_dependen_del_id_de_la_entrega`, `tests/test_paridad_golden.py::test_reordenar_las_filas_no_rompe_la_paridad` |
| M6 | Lo que obligaría a inventar se rechaza: referencia repetida o vacía, monedas mezcladas, importe ausente, moneda no ISO, lote sin nombre | `tests/test_cifras_control.py::test_lo_que_obligaria_a_inventar_se_rechaza`, `tests/test_cifras_control.py::test_un_lote_sin_nombre_se_rechaza` |
| M7 | La conciliación clasifica cada diferencia (FALTANTE, SOBRANTE, IMPORTE_DISTINTO, MONEDA_DISTINTA), ordenadas por referencia; lo idéntico CUADRA | `tests/test_cifras_control.py::test_lo_mismo_de_los_dos_lados_cuadra`, `tests/test_cifras_control.py::test_cada_alteracion_descuadra_con_la_diferencia_clasificada`, `tests/test_cifras_control.py::test_las_diferencias_salen_ordenadas_por_referencia`, `tests/test_cifras_control.py::test_el_receptor_sin_nada_de_un_lote_declarado_descuadra_todo` |
| M8 | Un lote sin filas no cuadra: es SIN_REGISTROS | `tests/test_cifras_control.py::test_un_lote_sin_filas_no_cuadra_es_sin_registros` |
| M9 | No se concilian lotes distintos y el emisor declara sólo los trabajos de su lote | `tests/test_cifras_control.py::test_no_se_concilian_lotes_distintos`, `tests/test_cifras_control.py::test_el_emisor_declara_solo_los_trabajos_de_ese_lote` |

## 9. Paridad contra el oráculo independiente · `tests/golden/`

| # | Regla | Pruebas |
|---|---|---|
| G1 | Emisor y receptor reproducen el golden del oráculo por el camino real (Orquestador → Enrutador → CanalLote), fila por fila | `tests/test_paridad_golden.py::test_el_conciliador_reproduce_el_golden`, `tests/test_paridad_golden.py::test_el_codigo_y_el_oraculo_coinciden_fila_por_fila` |
| G2 | El golden está al día con su oráculo, y la entrada del lote sembrado con la demo | `tests/test_paridad_golden.py::test_el_golden_esta_al_dia_con_su_oraculo`, `tests/test_paridad_golden.py::test_la_entrada_del_lote_sembrado_es_la_de_la_demo` |
| G3 | Control negativo: una alteración mínima (un centavo, una fila de más o de menos, otra moneda) rompe la paridad | `tests/test_paridad_golden.py::test_una_alteracion_minima_rompe_la_paridad` |
| G4 | La API publica las cifras del lote sembrado igual que el golden | `tests/test_paridad_golden.py::test_la_api_publica_las_cifras_del_lote_sembrado_igual_que_el_golden`, `tests/e2e/test_recorrido_e2e.py::test_recorrido_de_la_demo_y_reinicio_del_proceso` |

## 10. Persistencia (SQLite real) · `acuse/persistencia.py`

| # | Regla | Pruebas |
|---|---|---|
| P1 | Lo escrito sobrevive a cerrar y reabrir el archivo, y al reinicio del proceso | `tests/test_persistencia_sqlite.py::test_lo_escrito_sobrevive_a_cerrar_y_reabrir_el_archivo`, `tests/e2e/test_recorrido_e2e.py::test_recorrido_de_la_demo_y_reinicio_del_proceso` |
| P2 | El instante vuelve en UTC y es el mismo (también una hora repetida de otoño); lo ingenuo se guarda como UTC | `tests/test_persistencia_sqlite.py::test_el_archivo_devuelve_el_mismo_instante_en_utc`, `tests/test_persistencia_sqlite.py::test_una_fecha_sin_zona_se_guarda_como_utc` |
| P3 | La base no acepta un estado que el modelo no conoce, y uno escrito a mano no se lee en silencio | `tests/test_persistencia_sqlite.py::test_la_base_no_acepta_un_estado_que_el_modelo_no_conoce`, `tests/test_persistencia_sqlite.py::test_un_estado_desconocido_en_el_archivo_no_se_lee_en_silencio` |
| P4 | Crear el esquema es idempotente sobre un archivo con datos | `tests/test_persistencia_sqlite.py::test_crear_tablas_es_idempotente_sobre_un_archivo_con_datos` |
| P5 | Presupuesto de consultas: el tablero cuesta una consulta a cualquier tamaño; procesar, vencer y acusar, costo lineal | `tests/test_presupuesto_consultas.py::test_procesar_cuesta_lo_mismo_por_trabajo`, `tests/test_presupuesto_consultas.py::test_el_tablero_cuesta_una_consulta_sin_importar_el_tamano`, `tests/test_presupuesto_consultas.py::test_marcar_vencidas_lee_una_vez_y_escribe_por_vencida`, `tests/test_presupuesto_consultas.py::test_registrar_acuse_busca_una_vez_por_referencia` |

## 11. API y contrato · `acuse/api/app.py`, `docs/api/openapi.json`

| # | Regla | Pruebas |
|---|---|---|
| A1 | `/health` dice que el proceso responde, no que todo esté bien | `tests/test_api.py::test_health_responde_pero_no_afirma_que_todo_este_bien` |
| A2 | El contrato versionado es el que publica la app, cubre todas las rutas públicas y documenta cada operación con esquemas | `tests/test_contrato_openapi.py::test_el_contrato_versionado_es_el_que_publica_la_app`, `tests/test_contrato_openapi.py::test_el_contrato_cubre_todas_las_rutas_publicas`, `tests/test_contrato_openapi.py::test_cada_operacion_esta_documentada_con_esquemas` |
| A3 | La app cumple su contrato con datos generados desde él (Schemathesis, en proceso) | `tests/test_contrato_schemathesis.py::test_la_api_cumple_su_contrato` |
| A4 | Lo que el contrato no admite es 422 y no se coacciona; 6.0 sí es entero; un cuerpo ilegible es 400 | `tests/test_api_bordes.py::test_lo_que_el_contrato_no_admite_se_rechaza_con_422`, `tests/test_api_bordes.py::test_un_entero_escrito_como_6_punto_0_es_un_entero`, `tests/test_api_bordes.py::test_un_cuerpo_ilegible_es_400`, `tests/test_api_bordes.py::test_filtros_fuera_de_contrato_son_422` |
| A5 | Errores con motivo: canal o lote inexistente es 404 con lo que sí hay; consumir un síncrono es 409 | `tests/test_api_bordes.py::test_consumir_un_canal_que_no_existe_es_404_con_los_registrados`, `tests/test_api_bordes.py::test_las_cifras_de_un_lote_que_no_existe_son_404`, `tests/test_api_bordes.py::test_consumir_un_canal_sincrono_es_409_porque_no_tiene_buzon` |
| A6 | El tablero en «/» no tapa la API: método equivocado es 405, ruta inexistente 404; los sinónimos del tablero responden fuera del contrato | `tests/test_api_bordes.py::test_un_metodo_equivocado_es_405_no_404`, `tests/test_api_bordes.py::test_una_ruta_de_api_inexistente_es_404_y_el_tablero_sigue_en_la_raiz`, `tests/test_contrato_openapi.py::test_los_sinonimos_del_tablero_responden_fuera_del_contrato` |
| A7 | Los importes viajan como texto, nunca como número de punto flotante | `tests/test_contrato_openapi.py::test_los_importes_del_contrato_viajan_como_texto_no_como_numero` |
| A8 | El tablero lee lo mismo que el núcleo: consumir el lote acusa el corte, filtros por estado y canal, brechas igual al resumen, avance corto no vence nada | `tests/test_api_bordes.py::test_consumir_el_canal_por_lote_acusa_el_corte_completo`, `tests/test_api_bordes.py::test_los_filtros_de_entregas`, `tests/test_api_bordes.py::test_brechas_como_recurso_propio_coincide_con_el_resumen`, `tests/test_api_bordes.py::test_vencer_con_avance_explicito_corto_no_marca_nada` |
| A9 | El recorrido de la demo funciona contra la API arrancada como proceso | `tests/e2e/test_recorrido_e2e.py::test_recorrido_de_la_demo_y_reinicio_del_proceso` |

## 12. Arquitectura · `docs/arquitectura/README.md`

| # | Regla | Pruebas |
|---|---|---|
| X1 | Todo módulo del paquete tiene capa asignada | `tests/test_arquitectura.py::test_todo_modulo_del_paquete_tiene_capa` |
| X2 | Cada módulo importa sólo lo que su capa permite (el dominio, sólo biblioteca estándar) | `tests/test_arquitectura.py::test_cada_modulo_respeta_su_capa` |
| X3 | Control negativo: el verificador detecta cada clase de violación y deja pasar lo permitido | `tests/test_arquitectura.py::test_el_verificador_detecta_cada_violacion`, `tests/test_arquitectura.py::test_el_verificador_deja_pasar_lo_permitido` |

## 13. Servicio: aceptar · `acuse/servicio/` ([ADR 0007](adr/0007-postgresql-y-bandeja-de-salida.md))

| # | Regla | Pruebas |
|---|---|---|
| S1 | Un 202 significa que la entrega y su pendiente ya están guardados, juntos o ninguno | `tests/test_servicio_libro.py::test_aceptar_guarda_la_entrega_y_su_pendiente_juntas`, `tests/test_servicio_libro.py::test_si_el_pendiente_no_se_puede_guardar_tampoco_queda_la_entrega` |
| S2 | La misma clave con el mismo contenido es la misma entrega (200), también si llegan veinte a la vez | `tests/test_servicio_libro.py::test_la_misma_clave_con_lo_mismo_es_la_misma_entrega`, `tests/test_servicio_api.py::test_aceptar_es_202_y_repetir_es_200_con_la_misma_entrega`, `tests/test_servicio_postgres.py::test_veinte_peticiones_simultaneas_con_la_misma_clave_son_una_entrega` |
| S3 | La misma clave con otro contenido se rechaza y no cambia el original | `tests/test_servicio_libro.py::test_la_misma_clave_con_otro_contenido_no_pasa_ni_cambia_el_original`, `tests/test_servicio_api.py::test_reusar_una_clave_se_explica` |
| S4 | Sin ruta no se guarda nada, se dice por qué y la clave queda libre | `tests/test_servicio_libro.py::test_sin_ruta_no_se_guarda_nada_y_la_clave_queda_libre`, `tests/test_servicio_api.py::test_un_destino_que_no_existe_se_dice_en_la_cara`, `tests/test_servicio_ajustes.py::test_el_servicio_tampoco_tiene_canal_por_omision` |
| S5 | El importe llega como texto con dos decimales y mayor que cero, y los textos sin blancos a los lados: el servicio no redondea, no recorta ni adivina | `tests/test_servicio_api.py::test_el_servicio_no_redondea_ni_recorta_ni_adivina` |
| S6 | Sin una clave de idempotencia útil no se acepta nada | `tests/test_servicio_api.py::test_sin_una_clave_util_no_se_acepta_nada` |
| S7 | Sin base se contesta 503 y que se repita; un defecto del código no se disfraza de caída | `tests/test_servicio_api.py::test_sin_base_se_contesta_503_y_que_se_repita_con_la_misma_clave`, `tests/test_servicio_api.py::test_un_defecto_no_se_disfraza_de_caida` |
| S8 | Una configuración imposible no arranca, y dice cuál es el problema | `tests/test_servicio_ajustes.py::test_los_ajustes_salen_del_entorno`, `tests/test_servicio_ajustes.py::test_lo_imposible_no_arranca`, `tests/test_servicio_ajustes.py::test_las_rutas_incompletas_se_rechazan_al_leerlas` |
| S9 | Un pod no recibe tráfico hasta que la base tiene su esquema; después, una caída de la base no los saca a todos | `tests/test_servicio_api.py::test_el_pod_no_recibe_trafico_hasta_que_la_base_tiene_su_esquema` |
| S10 | Todo error tiene la misma forma (`error`, `detalle`), también los que decide el marco | `tests/test_servicio_api.py::test_todo_error_tiene_la_misma_forma` |
| S11 | Si la base acaba de no contestar, a las demás peticiones y a las medidas se les dice en el momento; una sola pregunta si ya volvió | `tests/test_servicio_corte.py::test_tras_una_falla_solo_pasa_una_a_preguntar`, `tests/test_servicio_corte.py::test_se_avisa_una_vez_al_abrir_y_otra_al_volver`, `tests/test_servicio_corte.py::test_un_desenlace_de_antes_no_cuenta`, `tests/test_servicio_corte.py::test_con_la_base_caida_la_api_no_pone_a_esperar_a_nadie`, `tests/test_servicio_corte.py::test_un_candado_o_una_consulta_lenta_no_abren_el_circuito` |
| S12 | Lo que la base no puede guardar se rechaza al entrar: contestar «repítelo» sería para siempre | `tests/test_servicio_api.py::test_lo_que_la_base_no_puede_guardar_se_rechaza_al_entrar` |
| S13 | Un «aceptado» espera a que otra instancia de la base lo tenga, también cuando la petición es repetida | `tests/test_servicio_postgres.py::test_ni_la_primera_vez_ni_al_repetir_se_oye_un_si_sin_otra_instancia_que_lo_tenga` |
| S14 | La versión anterior atiende y migra sobre la base que dejó una más nueva: siempre se puede regresar | `tests/test_servicio_esquema.py::test_la_version_anterior_atiende_y_migra_sobre_la_base_de_una_mas_nueva`, `tests/test_servicio_postgres.py::test_la_version_anterior_trabaja_sobre_la_base_de_una_mas_nueva` |
| S15 | Después de la primera, las migraciones sólo agregan | `tests/test_servicio_esquema.py::test_despues_de_la_primera_las_migraciones_solo_agregan`, `tests/test_servicio_esquema.py::test_el_revisor_de_migraciones_distingue_agregar_de_cambiar` |
| S16 | Migrar insiste en lo que se quita esperando (la base no está, una tabla ocupada); un error de la migración se dice en el momento | `tests/test_servicio_esquema.py::test_una_base_vacia_no_esta_al_dia_y_migrar_la_deja_lista`, `tests/test_servicio_esquema.py::test_migrar_insiste_en_lo_que_se_quita_esperando`, `tests/test_servicio_esquema.py::test_migrar_no_esconde_un_error_detras_de_cuatro_minutos_de_espera` |
| S17 | Toda espera a la base tiene tope, menos lo que tarde la consulta de una migración | `tests/test_servicio_postgres.py::test_toda_espera_tiene_tope_menos_la_consulta_de_una_migracion` |

## 14. Servicio: despachar ([ADR 0008](adr/0008-arriendo-y-reenvio.md))

| # | Regla | Pruebas |
|---|---|---|
| W1 | Lo tomado por un despachador no lo toma otro hasta que vence su arriendo; dos a la vez toman distintas | `tests/test_servicio_libro.py::test_lo_tomado_no_lo_ve_nadie_mas_hasta_que_vence_su_arriendo`, `tests/test_servicio_postgres.py::test_dos_despachadores_a_la_vez_nunca_toman_la_misma`, `tests/test_servicio_postgres.py::test_lo_que_se_deja_a_medias_lo_termina_otro` |
| W2 | Un proceso que despierta tarde no pisa lo que hizo el que lo relevó | `tests/test_servicio_libro.py::test_un_despachador_que_despierta_tarde_no_pisa_lo_que_hizo_el_otro` |
| W3 | Cada despachador atiende sólo su canal, de lo más viejo a lo más nuevo | `tests/test_servicio_libro.py::test_cada_despachador_toma_solo_lo_de_su_canal_y_primero_lo_mas_viejo` |
| W4 | Que el receptor conteste que sí NO es una entrega | `tests/test_servicio_libro.py::test_que_el_receptor_conteste_que_si_no_es_una_entrega` |
| W5 | Una falla se reintenta cada vez más espaciada, con tope y con azar | `tests/test_servicio_libro.py::test_una_falla_se_reintenta_cada_vez_mas_espaciada`, `tests/test_servicio_despachador.py::test_el_retroceso_se_duplica_con_tope_y_con_azar` |
| W6 | Lo que el receptor nunca va a aceptar se aparta y sigue contando como pendiente. Sólo una persona con nombre lo reabre o lo cierra, y cerrarlo no lo vuelve entregado | `tests/test_servicio_libro.py::test_lo_que_el_receptor_nunca_va_a_aceptar_espera_a_una_persona`, `tests/test_servicio_libro.py::test_cerrar_una_apartada_no_la_vuelve_entregada_y_deja_escrito_quien_y_por_que`, `tests/test_servicio_api.py::test_lo_apartado_lo_reabre_o_lo_cierra_una_persona_y_queda_escrito` |
| W7 | Sin acuse a tiempo se manda lo mismo, byte por byte y con la misma clave | `tests/test_servicio_libro.py::test_sin_acuse_a_tiempo_se_vuelve_a_mandar_lo_mismo_byte_por_byte`, `tests/test_servicio_despachador.py::test_cada_envio_lleva_su_clave_y_su_numero_de_intento` |
| W8 | A un receptor lento se le espera el doble en cada reenvío, hasta ocho veces el plazo | `tests/test_servicio_libro.py::test_a_un_receptor_lento_se_le_espera_el_doble_en_cada_reenvio` |
| W9 | El código que contesta el receptor decide: éxito, reintento o apartar; no contestar es reintento | `tests/test_servicio_despachador.py::test_lo_que_contesta_el_receptor_decide_si_se_reintenta`, `tests/test_servicio_despachador.py::test_no_contestar_tambien_es_un_resultado` |
| W10 | El arriendo alcanza aunque el receptor agote todas sus esperas, o el proceso no arranca | `tests/test_servicio_ajustes.py::test_el_arriendo_tiene_que_alcanzar_aunque_el_receptor_agote_todas_sus_esperas` |
| W11 | Una vuelta toma, manda y asienta; al pedirle que pare termina lo tomado y no toma más | `tests/test_servicio_despachador.py::test_una_vuelta_toma_manda_y_asienta`, `tests/test_servicio_despachador.py::test_al_pedirle_que_pare_termina_lo_que_ya_tomo` |
| W12 | Sin base el despachador insiste; la sonda de vida sólo falla si de verdad dejó de dar vueltas | `tests/test_servicio_despachador.py::test_sin_base_el_despachador_insiste_y_no_se_da_por_muerto`, `tests/test_servicio_despachador.py::test_la_salud_y_las_medidas_se_consultan_por_http` |
| W13 | Del receptor sólo importa el código: uno que no termina de contestar no detiene al despachador, y con uno que contesta sin cuerpo se reúsa la conexión | `tests/test_servicio_despachador.py::test_un_banco_que_no_deja_de_hablar_no_detiene_al_despachador`, `tests/test_servicio_despachador.py::test_la_conexion_se_vuelve_a_usar_si_el_banco_contesta_sin_cuerpo` |
| W14 | Si el receptor confirma mientras se le manda otra copia, la entrega se queda cerrada y no cuenta como arriendo perdido | `tests/test_servicio_libro.py::test_si_confirma_mientras_se_le_manda_otra_copia_no_se_reabre_ni_cuenta_como_perdida` |

## 15. Servicio: acusar ([ADR 0002](adr/0002-acuse-verificable.md))

| # | Regla | Pruebas |
|---|---|---|
| Q1 | Sólo cierra la entrega un acuse con la huella de lo que se mandó | `tests/test_servicio_libro.py::test_el_acuse_con_la_huella_correcta_cierra_la_entrega`, `tests/test_servicio_libro.py::test_un_acuse_de_otro_contenido_no_es_una_entrega` |
| Q2 | Un acuse repetido no cambia quién ni cuándo | `tests/test_servicio_libro.py::test_un_acuse_repetido_no_cambia_quien_ni_cuando` |
| Q3 | Un acuse que se adelanta al asiento se pide de nuevo; uno tardío queda escrito y lo cierra el reenvío | `tests/test_servicio_libro.py::test_un_acuse_que_se_adelanta_al_asiento_se_repite_y_entra`, `tests/test_servicio_libro.py::test_un_acuse_tardio_queda_escrito_y_lo_cierra_el_reenvio` |
| Q4 | Un acuse de algo que nadie mandó queda en la bitácora | `tests/test_servicio_libro.py::test_un_acuse_de_algo_que_nadie_mando_queda_en_la_bitacora` |
| Q5 | Cada receptor firma con su propia llave: la firma cubre el cuerpo y la hora, y caduca | `tests/test_servicio_ajustes.py::test_cada_quien_necesita_su_propia_llave`, `tests/test_servicio_api.py::test_solo_quien_tiene_la_llave_puede_acusar`, `tests/test_servicio_api.py::test_la_firma_cubre_el_cuerpo_y_la_hora` |
| Q6 | Acuse y el banco calculan la huella por separado y les da lo mismo | `tests/test_servicio_api.py::test_acuse_y_banco_calculan_la_misma_huella_por_separado` |
| Q7 | Despachar y acusar a la vez sobre las mismas filas no se bloquea y cierra cada entrega una vez | `tests/test_servicio_postgres.py::test_despachar_y_acusar_a_la_vez_termina_sin_bloqueos_y_con_una_de_cada` |
| Q8 | Un acuse vale aunque al mandar no se haya oído la respuesta, también sobre lo apartado; si una persona ya lo había cerrado, queda avisado ([ADR 0012](adr/0012-a-que-acuse-se-le-cree.md)) | `tests/test_servicio_libro.py::test_un_acuse_vale_aunque_al_mandar_no_se_haya_oido_la_respuesta`, `tests/test_servicio_libro.py::test_un_acuse_cierra_lo_apartado_y_avisa_si_alguien_ya_lo_habia_cerrado`, `tests/test_servicio_muertes.py::test_un_banco_que_siempre_contesta_tarde_tambien_cierra_sus_pagos` |
| Q9 | Un receptor no puede confirmar lo que se le mandó a otro ni hacerse pasar por él | `tests/test_servicio_libro.py::test_un_banco_no_puede_confirmar_lo_que_se_le_mando_a_otro`, `tests/test_servicio_api.py::test_un_banco_no_puede_hacerse_pasar_por_otro_ni_confirmar_lo_ajeno` |

## 16. Servicio: lo prometido y cómo se comprueba · `laboratorio/`

| # | Regla | Pruebas |
|---|---|---|
| Z1 | En las 144 historias de dos muertes seguidas (despachador × banco) no se pierde ni se duplica un pago | `tests/test_servicio_muertes.py::test_en_144_historias_de_muertes_no_se_pierde_ni_se_duplica_un_pago` |
| Z2 | Control negativo: un emisor que se conforma con un 202 pierde 17 en ese mismo recorrido, y es justo lo que el cuadre dice que salvó el acuse | `tests/test_servicio_muertes.py::test_un_emisor_que_se_conforma_con_un_202_pierde_17_en_ese_mismo_recorrido`, `tests/test_servicio_muertes.py::test_lo_que_el_cuadre_dice_que_salvo_el_acuse_es_lo_que_pierde_quien_no_lo_espera` |
| Z3 | Lo pendiente envejece aunque nadie haga nada; lo apartado se cuenta, pero no le presta su edad a lo demás; y «no hay» no se publica igual que «no se sabe» | `tests/test_servicio_libro.py::test_lo_pendiente_envejece_aunque_nadie_haga_nada`, `tests/test_servicio_libro.py::test_lo_apartado_se_cuenta_pero_no_le_presta_su_edad_a_las_demas`, `tests/test_servicio_api.py::test_las_medidas_distinguen_que_no_hay_de_que_no_se_sabe` |
| Z4 | Una entrega se explica sola: estado, importe e historia completa | `tests/test_servicio_api.py::test_una_entrega_se_explica_sola` |
| Z5 | Tres cuentas iguales cuadran. Cada cosa que revisa el cuadre tiene su alteración, y cada una sale a la luz por su motivo y con código de salida | `tests/test_laboratorio_cuadre.py::test_tres_cuentas_iguales_cuadran_y_dan_sus_cifras`, `tests/test_laboratorio_cuadre.py::test_el_control_negativo_cubre_cada_motivo_del_cuadre`, `tests/test_laboratorio_cuadre.py::test_cada_alteracion_sale_a_la_luz_por_su_motivo`, `tests/test_laboratorio_cuadre.py::test_en_la_consola_falla_con_codigo_de_salida` |
| Z6 | Lo que el cliente pidió y nunca le contestaron puede estar o no; si está, tuvo que llegar | `tests/test_laboratorio_cuadre.py::test_lo_que_se_pidio_sin_respuesta_puede_estar_o_no_pero_si_esta_tuvo_que_llegar` |
| Z7 | El cuadre cuenta lo que salvó el acuse y lo que salvó la clave. Que la segunda copia se guarde antes no vuelve perdida a la primera | `tests/test_laboratorio_cuadre.py::test_cuenta_lo_que_salvo_el_acuse_y_lo_que_salvo_la_clave`, `tests/test_servicio_muertes.py::test_si_una_copia_posterior_se_guarda_antes_la_primera_no_cuenta_como_perdida` |
| Z8 | La carga es repetible y su resumen no esconde los errores | `tests/test_laboratorio_cuadre.py::test_la_carga_es_la_misma_para_la_misma_semilla`, `tests/test_laboratorio_cuadre.py::test_el_resumen_de_la_carga_no_esconde_los_errores` |
| Z9 | Quien comprueba no importa nada de quien es comprobado | `tests/test_arquitectura.py::test_quien_comprueba_no_usa_las_cuentas_de_quien_es_comprobado` |
| Z10 | Las migraciones dejan el mismo esquema que el código, y el índice de pendientes sólo guarda lo abierto | `tests/test_servicio_postgres.py::test_las_migraciones_dejan_el_mismo_esquema_que_el_codigo`, `tests/test_servicio_postgres.py::test_el_indice_de_pendientes_solo_guarda_lo_abierto` |
| Z11 | El contrato versionado del servicio es el que publica, sin lo de operarlo, y lo cumple con datos generados desde él | `tests/test_contrato_openapi.py::test_el_contrato_del_servicio_es_el_que_publica_y_no_publica_lo_de_operarlo`, `tests/test_contrato_schemathesis.py::test_el_servicio_cumple_su_contrato` |
| Z12 | Lo que vigila una alarma existe en cero desde el arranque: el primer caso también cuenta | `tests/test_servicio_api.py::test_los_contadores_que_vigila_una_alarma_existen_en_cero_desde_el_arranque` |
| Z13 | Toda alarma se prueba sonando, mira medidas que el servicio publica y dice qué hacer en el RUNBOOK | `tests/test_observabilidad.py::test_toda_alarma_se_prueba_sonando`, `tests/test_observabilidad.py::test_alarmas_y_tablero_miran_medidas_que_existen`, `tests/test_observabilidad.py::test_toda_alarma_dice_que_hacer_y_el_runbook_lo_explica` |
| Z14 | El laboratorio sale en rojo si algo no cumplió, si ya no había carga o si las cuentas no cuadran | `tests/test_laboratorio_caos.py::test_una_corrida_buena_no_tiene_problemas_y_su_resumen_da_las_cifras`, `tests/test_laboratorio_caos.py::test_cualquier_cosa_mal_pone_la_corrida_en_rojo`, `tests/test_laboratorio_caos.py::test_una_falla_que_no_sale_como_se_esperaba_se_anota_y_se_repara_antes_de_seguir`, `tests/test_laboratorio_caos.py::test_a_cada_falla_se_le_cuenta_lo_que_vio_el_cliente_mientras_duro`, `tests/test_laboratorio_caos.py::test_esperar_se_rinde_y_dice_por_que` |
| Z15 | Lo que presume el README sale de una corrida guardada, buena y que se puede ir a ver: sus cifras y su gráfica son las de ahí, y donde no hubo lecturas la línea se corta | `tests/test_evidencia.py::test_la_corrida_que_se_presume_salio_bien`, `tests/test_evidencia.py::test_la_grafica_guardada_es_la_de_esa_corrida`, `tests/test_evidencia.py::test_las_cifras_del_README_son_las_de_esa_corrida`, `tests/test_evidencia.py::test_la_linea_se_corta_donde_no_hubo_lecturas` |
| Z16 | A qué banco iba cada pago lo dice el cliente, no lo que anotó Acuse | `tests/test_laboratorio_cuadre.py::test_solo_el_cliente_sabe_a_que_banco_iba` |
| Z17 | Una llave en el estado de Terraform, o en manos del banco que no es, se encuentra | `tests/test_laboratorio_caos.py::test_una_llave_donde_no_debe_estar_se_encuentra` |
| Z18 | Lo que enseña la demo publicada es lo que hizo el servicio: sus 144 historias por emisor son las que se graban aquí, y un navegador comprueba que en la página se ve cada una como fue y se cuenta lo mismo que en el cuadre | `tests/test_demo.py::test_las_historias_de_la_demo_son_las_que_corre_el_servicio`, `tests/test_demo.py::test_la_pagina_ensena_cada_historia_como_la_corrio_el_servicio`, `tests/test_demo.py::test_la_pagina_cuenta_lo_mismo_que_el_cuadre` |
| Z19 | La demo dice lo mismo en español y en inglés, tiene texto para cada paso, y sus cifras son las de la corrida guardada | `tests/test_demo.py::test_la_pagina_dice_lo_mismo_en_los_dos_idiomas_y_tiene_texto_para_cada_paso`, `tests/test_demo.py::test_las_cifras_de_la_demo_son_las_de_la_corrida_guardada` |
| Z20 | La demo nunca se queda en blanco: con un idioma que no existe abre en uno que sí, y si no puede cargar sus historias lo dice | `tests/test_demo.py::test_un_idioma_que_no_existe_no_deja_la_pagina_en_blanco`, `tests/test_demo.py::test_si_faltan_las_historias_la_pagina_lo_dice` |

## 17. La nube: lo que dicen los documentos · `plataforma/aws/` ([ADR 0013](adr/0013-la-nube-en-terraform.md))

Lo que promete la infraestructura se prueba con Terraform, en `plataforma/aws/nube/nube.tftest.hcl`.

| # | Regla | Pruebas |
|---|---|---|
| N1 | Cada alarma de la base dice qué hacer, en una sección del RUNBOOK que existe | `tests/test_nube.py::test_cada_alarma_de_la_base_dice_que_hacer_en_una_seccion_que_existe` |
| N2 | Lo que el ensayo deja fuera existe en la pila, y el documento dice cuántas piezas son | `tests/test_nube.py::test_lo_que_el_ensayo_deja_fuera_existe_en_la_pila_y_esta_dicho` |
| N3 | La tabla de costos suma, y el aviso de gasto queda arriba de ella | `tests/test_nube.py::test_la_tabla_de_costos_suma_y_el_aviso_queda_arriba` |

## 18. Servicio: quién pide ([ADR 0014](adr/0014-quien-pide-un-pago.md))

| # | Regla | Pruebas |
|---|---|---|
| L1 | Nadie pide, consulta ni opera sin firmar, y un nombre desconocido recibe la misma respuesta que una firma mala | `tests/test_servicio_api.py::test_nadie_pide_ni_consulta_ni_opera_sin_firmar` |
| L2 | La firma cubre lo que decide un pago: el método, la ruta, la clave, el cuerpo y la hora | `tests/test_servicio_api.py::test_la_firma_del_cliente_cubre_todo_lo_que_decide_un_pago` |
| L3 | Cada cliente ve sólo lo suyo, y lo ajeno se contesta como si no existiera. Operación ve todo | `tests/test_servicio_api.py::test_cada_cliente_ve_solo_lo_suyo_y_operacion_ve_todo` |
| L4 | La clave que ya usó otro cliente no devuelve su pago ni cuenta nada de él | `tests/test_servicio_api.py::test_la_clave_de_otro_cliente_no_devuelve_ni_cuenta_su_pago` |
| L5 | Quien pide pagos no los reabre ni los cierra, y quien los opera no puede pedirlos | `tests/test_servicio_api.py::test_pedir_pagos_y_operarlos_son_dos_llaves_distintas` |
| L6 | Lo aceptado antes de que hubiera clientes se puede repetir igual, sin duplicarlo | `tests/test_servicio_libro.py::test_lo_aceptado_antes_de_que_hubiera_clientes_se_puede_repetir` |
| L7 | Mientras una llave cambia valen las dos: ninguna petición se queda fuera | `tests/test_servicio_ajustes.py::test_mientras_una_llave_cambia_valen_las_dos` |
| L8 | La API no arranca sin saber a quién creerle. El despachador sí: a él no se le da ninguna llave | `tests/test_servicio_ajustes.py::test_la_api_no_arranca_sin_saber_a_quien_creerle_y_el_despachador_si` |
| L9 | Lo que el RUNBOOK dice que se teclee para operar firma como el servicio espera | `tests/test_servicio_runbook.py::test_lo_que_se_teclea_segun_el_runbook_lo_acepta_el_servicio` |
