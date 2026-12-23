// Las cuentas de la página. Las historias no se calculan aquí: las grabó el servicio (tests/historias.py) y vienen en
// historias.json, 144 por emisor. tests/test_demo.py exige que el archivo y estas cuentas sean los del programa.

/** Dónde está la historia: qué se cae en cada envío, cada uno [emisor 0-2, banco 0-3]; 0 es que no se cae. */
export const indice = ([e1, b1], [e2, b2]) => (e1 * 4 + b1) * 12 + e2 * 4 + b2;

export const perdida = (historia) => historia.veces === 0;
export const repetida = (historia) => historia.veces > 1;

/** Cuántas veces salió hacia el banco. */
export const envios = (historia) => historia.rondas.flat().filter((paso) => paso === 'manda').length;

export const contar = (historias) => ({
  perdidas: historias.filter(perdida).length,
  repetidas: historias.filter(repetida).length,
});
