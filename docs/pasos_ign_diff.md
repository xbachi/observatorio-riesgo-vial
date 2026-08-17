# Diff pasos del IGN vs. catálogo propio

158 pasos en la capa IGN `ign:pasos_de_fronteras_internacionales`. Generado por `cli.py pasos-ign cargar` — NO modifica `config/pasos_fronterizos.yaml` ni `paso_continuidad_vial`: es sólo para que un humano decida.

## Pasos del IGN que faltan en el YAML (10)

| nombre IGN | prov | canónico | lat | lon | cruce_pfi |
|---|---|---|---|---|---|
| PANAMBÍ - VERACRUZ | MISIONES | panambi_veracruz | -27.73189 | -54.90821 | FLUVIAL |
| BARRA BONITA - MBIGUÁ | MISIONES | barra_bonita_mbigua | -27.60422 | -54.83973 | FLUVIAL |
| AURORA - PRATOS | MISIONES | aurora_pratos | -27.49823 | -54.51710 | FLUVIAL |
| IGUAZÚ - FOZ DO IGUAÇU | MISIONES | iguazu_foz_do_iguacu | -25.58877 | -54.56149 | TERRESTRE |
| HUA HUM FLUVIAL | NEUQUÉN | hua_hum_fluvial | -40.10323 | -71.67350 | FLUVIAL |
| RÍO PUELO FLUVIAL | CHUBUT | rio_puelo_fluvial | -42.10530 | -71.72847 | FLUVIAL |
| CERRO REDONDO - DANIEL FRONTERA | SANTA CRUZ | cerro_redondo_daniel_frontera | -52.22342 | -68.94627 | TERRESTRE |
| CLORINDA - PUERTO JOSÉ A. FALCON | FORMOSA | clorinda_puerto_jose_a_falcon | -25.26428 | -57.72441 | TERRESTRE |
| MINAS ÑUBLE | NEUQUÉN | minas_nuble | -36.88336 | -71.13286 | TERRESTRE |
| ESCOMBRERA CERRO AMARILLO | SAN JUAN | escombrera_cerro_amarillo | -31.69329 | -70.49536 | TERRESTRE |

## Coordenadas que difieren > 2 km (29)

Referencia: última observación con geometría de punto de `pasos_ar`/`pasos_gna`/`pasos_cl` para el mismo paso canónico.

| canónico | lat/lon IGN | lat/lon conocido | distancia (km) |
|---|---|---|---|
| puerto_yapeyu_puerto_san_marcos | -29.49734, -56.83689 | -29.46828, -56.80885 | 4.22 |
| puerto_cruz_itaqui | -29.15613, -56.60306 | -29.17923, -56.63249 | 3.84 |
| san_francisco | -26.87347, -68.29856 | -26.91364, -68.12922 | 17.38 |
| pircas_negras | -28.06976, -69.29927 | -28.17370, -69.14500 | 19.04 |
| agua_negra | -30.19288, -69.82611 | -30.32780, -69.23610 | 58.62 |
| ojotas | -31.91856, -70.24027 | -31.91850, -70.31450 | 7.01 |
| cristo_redentor | -32.81464, -70.08270 | -32.82110, -69.92320 | 14.92 |
| portillo_piuquenes | -33.63171, -69.87568 | -33.61380, -69.49850 | 34.98 |
| cajon_maipo | -34.22253, -69.80109 | -34.19090, -69.70440 | 9.56 |
| vergara | -35.20573, -70.52035 | -35.25110, -70.50220 | 5.31 |
| pehuenche | -35.98193, -70.39425 | -35.79497, -70.14326 | 30.72 |
| pichachen | -37.45368, -71.12408 | -37.36680, -71.01180 | 13.84 |
| copahue | -37.82586, -71.12845 | -37.81490, -71.09330 | 3.32 |
| carirrine | -39.78890, -71.68129 | -39.82320, -71.64140 | 5.11 |
| cardenal_antonio_samore | -40.71260, -71.94440 | -40.72920, -71.80920 | 11.54 |
| perez_rosales | -41.06929, -71.82763 | -41.07990, -71.80740 | 2.07 |
| vuriloche | -41.22471, -71.85820 | -41.23280, -71.77010 | 7.42 |
| rio_puelo | -42.10390, -71.72775 | -42.09810, -71.68190 | 3.84 |
| rio_mayer_ribera_norte | -48.20728, -72.31312 | -48.25160, -72.22270 | 8.32 |
| puerto_almanza_puerto_williams | -54.89442, -67.57992 | -54.79639, -68.26635 | 45.28 |
| buta_mallin | -37.21138, -71.11995 | -37.22380, -71.09380 | 2.7 |
| portezuelo_divisoria | -48.96117, -72.81650 | -48.99890, -72.83940 | 4.52 |
| yacireta_yacireta | -27.48231, -56.72125 | -27.48760, -56.68600 | 3.53 |
| puerto_san_antonio_apipe_puerto_ayolas | -27.50428, -56.74062 | -27.48203, -56.71192 | 3.76 |
| puerto_ituzaingo_puerto_ayolas | -27.58170, -56.69732 | -27.48531, -56.70322 | 10.73 |
| puerto_mani_puerto_bella_vista_sur | -27.10280, -55.51903 | -27.11455, -55.54958 | 3.29 |
| puerto_posadas_puerto_pacu_cua | -27.36970, -55.86427 | -27.35190, -55.90913 | 4.85 |
| puerto_concordia_salto | -31.38862, -57.97946 | -31.40371, -58.00215 | 2.73 |
| puerto_luis_constitucion | -31.17250, -57.91331 | -31.20979, -57.93082 | 4.47 |

## Continuidad vial: IGN vs. `paso_continuidad_vial` (0)

El IGN publica `cruce_pfi` (TERRESTRE/FLUVIAL/LACUSTRE) para cada paso: es una fuente que la migración 077 no tenía cuando clasificó el catálogo a mano. Estas filas son candidatas a revisar, no una corrección automática.

| canónico | cruce_pfi (IGN) | continuidad (catálogo) |
|---|---|---|

## Sin referencia de coordenadas (63)

Pasos conocidos por el YAML para los que ninguna fuente con lat/lon real (`pasos_ar`/`pasos_gna`/`pasos_cl`) tiene todavía una observación: no se comparó ninguna coordenada contra la nada.

| nombre IGN | canónico |
|---|---|
| SALVADOR MAZZA - YACUIBA | salvador_mazza_yacuiba |
| PUERTO CHALANAS - BERMEJO | puerto_chalanas_bermejo |
| AGUAS BLANCAS - BERMEJO | aguas_blancas_bermejo |
| EL CONDADO - LA MÁMORA | condado_mamora |
| LA QUIACA - VILLAZÓN | quiaca_villazon |
| PASO DE LOS LIBRES - URUGUAYANA | libres_uruguayana |
| SANTO TOMÉ - SÃO BORJA | santo_tome_sao_borja |
| PUERTO SAN ISIDRO - SAN ISIDRO | puerto_san_isidro_san_isidro |
| PUERTO SANTA MARÍA - COLONIA FLORIDA | puerto_santa_maria_colonia_florida |
| PASO DE LA BARCA - PORTO XAVIER | barca_porto_xavier |
| PUERTO ALBA POSSE - PORTO MAUA | puerto_alba_posse_porto_maua |
| PEPIRÍ GUAZU - SAO MIGUEL | pepiri_guazu_sao_miguel |
| BERNARDO DE IRIGOYEN - DIONISIO CERQUEIRA | bernardo_irigoyen_dionisio_cerqueira |
| SAN ANTONIO - SANTO ANTONIO | san_antonio_santo_antonio |
| ANDRESITO - CAPANEMA | andresito_capanema |
| LAS PAMPAS | pampas |
| RÍO FRIAS | rio_frias |
| PAMPA ALTA | pampa_alta |
| COYHAIQUE | coyhaique |
| TRIANA | triana |
| HUEMULES | huemules |
| JEINEMENI | jeinimeni |
| RÍO MOSCO | rio_mosco |
| LAGO SAN MARTIN - O'HIGGINS | lago_san_martin_o_higgins |
| RÍO DON GUILLERMO | rio_don_guillermo |
| DOROTEA | dorotea |
| LAURITA - CASAS VIEJAS | laurita_casas_viejas |
| INTEGRACION AUSTRAL | integracion_austral |
| SAN SEBASTIÁN | san_sebastian |
| MARCONI | marconi |
| MONTE DINERO | monte_dinero |
| PUERTO MADO - PUERTO LOMAS VALENTINAS | puerto_mado_puerto_lomas_valentinas |
| PUERTO VICTORIA - CAPITÁN URBINA | puerto_victoria_capitan_urbina |
| PUERTO PINARES - CARLOS ANTONIO LOPEZ | puerto_pinares_carlos_antonio_lopez |
| PUERTO ELDORADO - PUERTO MAYOR JULIO OTAÑO | puerto_eldorado_puerto_mayor_julio_otano |
| PUERTO PIRAY - PUERTO 7 DE AGOSTO | puerto_piray_puerto_7_agosto |
| PUERTO MONTECARLO - PUERTO APÉ AIMÉ | puerto_montecarlo_puerto_ape_aime |
| PUERTO PARANAY - COLONIA ALBORADA | puerto_paranay_colonia_alborada |
| PUERTO GARUHAPÉ - PUERTO 3 DE MAYO | puerto_garuhape_puerto_3_mayo |
| PUERTO RICO - PUERTO TRIUNFO | puerto_rico_puerto_triunfo |
| PUERTO LEONI - PUERTO TRIUNFO | puerto_leoni_puerto_triunfo |
| POSADAS - ENCARNACIÓN | posadas_encarnacion |
| PUERTO FORMOSA - PUERTO ALBERDI | puerto_formosa_puerto_alberdi |
| PASARELA LA FRATERNIDAD | pasarela_fraternidad |
| COLONIA GENERAL BELGRANO- GENERAL BRUGUEZ | colonia_general_belgrano_general_bruguez |
| ISLETA - PARAJE ROJAS SILVA | isleta_paraje_rojas_silva |
| PASO EL REMANSO - LA VERDE | remanso_verde |
| PASO LAMADRID - MISIÓN SAN LEONARDO | lamadrid_mision_san_leonardo |
| PUERTO LAS PALMAS - PUERTO HUMAITÁ | puerto_palmas_puerto_humaita |
| PUERTO BERMEJO - PUERTO PILAR | puerto_bermejo_puerto_pilar |
| MISION LA PAZ - POZO HONDO | mision_paz_pozo_hondo |
| PUERTO GUAZÚ GUAZUCITO - CARMELO | puerto_guazu_guazucito_carmelo |
| PUERTO MARTÍN GARCÍA - CARMELO | puerto_martin_garcia_carmelo |
| PUERTO PARANACITO - NUEVA PALMIRA | puerto_paranacito_nueva_palmira |
| PUERTO BOCA DEL GUALEGUAYCHÚ - FRAY BENTOS | puerto_boca_gualeguaychu_fray_bentos |
| GUALEGUAYCHÚ - FRAY BENTOS | gualeguaychu_fray_bentos |
| PUERTO CONCEPCIÓN DEL URUGUAY - PAYSANDÚ | puerto_concepcion_uruguay_paysandu |
| COLÓN - PAYSANDU | colon_paysandu |
| PUERTO COLÓN - PUERTO PAYSANDU | puerto_colon_puerto_paysandu |
| CONCORDIA - SALTO | concordia_salto |
| PUERTO FEDERACIÓN - VILLA CONSTITUCIÓN | puerto_federacion_villa_constitucion |
| PUERTO MONTE CASEROS - BELLA UNIÓN | puerto_monte_caseros_bella_union |
| PUERTO SANTA ELOÍSA - BELÉN | puerto_santa_eloisa_belen |
