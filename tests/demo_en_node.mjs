// Lo que la página cuenta y dice, visto desde Node, para que tests/test_demo.py lo compare con el programa.
import { readFileSync } from 'node:fs';
import { contar, indice } from '../demo/historias.mjs';
import { TEXTOS } from '../demo/textos.mjs';

const { confiado, courier } = JSON.parse(readFileSync(new URL('../demo/historias.json', import.meta.url), 'utf8'));
const caidas = [0, 1, 2].flatMap((emisor) => [0, 1, 2, 3].map((banco) => [emisor, banco]));
process.stdout.write(JSON.stringify({
  textos: TEXTOS,
  orden: caidas.flatMap((primera) => caidas.map((segunda) => indice(primera, segunda))),
  cuentas: { confiado: contar(confiado), courier: contar(courier) },
}));
