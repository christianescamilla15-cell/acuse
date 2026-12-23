import { contar, envios, indice, perdida, repetida } from './historias.mjs';
import { TEXTOS } from './textos.mjs';

const IMPORTE = 1520.75;
const EL_BANCO_ANTES_DE_GUARDAR = 12;       // la historia que más enseña: sólo eso se cae, y en la primera vuelta
const AVISOS = new Set(['acusada', 'ya_acusada', 'tardia', 'aun_no_enviada']);

const pedido = new URLSearchParams(location.search).get('lang');
const idioma = Object.hasOwn(TEXTOS, pedido) ? pedido : navigator.language.startsWith('es') ? 'es' : 'en';
const T = TEXTOS[idioma];
const $ = (selector, en = document) => en.querySelector(selector);
const decir = (clave, datos = {}) => T[clave].replace(/\{(\w+)\}/g, (_, dato) => datos[dato]);
const dinero = (n) => `$${n.toLocaleString('en-US', { minimumFractionDigits: 2 })}`;
const VECES = { es: ['', 'una vez', 'dos veces', 'tres veces'], en: ['', 'once', 'twice', 'three times'] }[idioma];

function nodo(etiqueta, texto = '', clase = '') {
  const n = document.createElement(etiqueta);
  n.textContent = texto;
  if (clase) n.className = clase;
  return n;
}

function traducir() {
  document.documentElement.lang = idioma;
  document.title = `Courier · ${T.titulo}`;
  $('meta[name="description"]').content = T.descripcion;
  for (const n of document.querySelectorAll('[data-t]')) n.textContent = T[n.dataset.t];
  const otro = idioma === 'es' ? 'en' : 'es';
  Object.assign($('#idioma'), { textContent: T.otro_idioma, href: `?lang=${otro}`, hreflang: otro, lang: otro });
}

traducir();
const historias = await fetch('historias.json').then((respuesta) => respuesta.json()).catch((error) => {
  $('#sin-historias').hidden = false;
  throw error;
});
const caidas = [{ emisor: 0, banco: 0 }, { emisor: 0, banco: 0 }];      // una por vuelta; 0 es que no se cae
const elegida = () => indice(...caidas.map((c) => [c.emisor, c.banco]));
let actual = 0;

// ------------------------------------------------------------------------------------------------------- las tiras

function renglon(paso, vuelta, confiado) {
  const clave = paso === 'toma' && vuelta > 0 ? 'retoma' : confiado && AVISOS.has(paso) ? 'nadie_lee' : paso;
  const caida = !paso.startsWith('muere') ? '' : ['muere_ocioso', 'muere_vacio'].includes(paso) ? 'sin-efecto' : 'caida';
  return nodo('li', T[clave], caida);
}

function imprimir(tira, historia, confiado, despacio) {
  const partes = historia.rondas.flatMap((pasos, vuelta) => pasos.length === 0 ? [] : [
    nodo('h3', T[`vuelta_${vuelta + 1}`]),
    lista(pasos, vuelta, confiado),
  ]);
  $('.pago', tira).textContent = `LIQ-${String(actual).padStart(4, '0')}  ${dinero(IMPORTE)}`;
  $('.rondas', tira).replaceChildren(...partes);
  $('.abonado', tira).textContent = dinero(perdida(historia) ? 0 : IMPORTE);
  $('.nota', tira).textContent = repetida(historia) ? decir('veces', { veces: VECES[historia.veces] }) : '';
  $('.sello', tira).textContent = T[perdida(historia) ? 'perdido' : 'llego'];
  tira.classList.toggle('perdida', perdida(historia));
  // Cada renglón sale cuando le toca, como en una impresora. Con el movimiento reducido, el CSS los saca todos juntos.
  tira.querySelectorAll('.rondas h3, .rondas li, .cuenta').forEach((n, i) => n.style.setProperty('--turno', i));
  tira.classList.remove('imprime');
  if (despacio) {
    tira.getBoundingClientRect();       // sin esta lectura el navegador junta los dos cambios y no vuelve a empezar
    tira.classList.add('imprime');
  }
}

function lista(pasos, vuelta, confiado) {
  const ul = nodo('ul');
  ul.append(...pasos.map((paso) => renglon(paso, vuelta, confiado)));
  return ul;
}

function pintar(despacio = true) {
  actual = elegida();
  const otro = historias.confiado[actual];
  const courier = historias.courier[actual];
  imprimir($('#confiado'), otro, true, despacio);
  imprimir($('#courier'), courier, false, despacio);
  for (const caja of document.querySelectorAll('.formato input')) {
    caja.checked = caidas[caja.dataset.vuelta][caja.dataset.quien] === Number(caja.dataset.momento);
  }
  $('#estado').textContent = actual === 0 ? T.estado_inicio
    : decir(perdida(otro) ? 'estado_perdido' : 'estado_llego', { envios: VECES[envios(courier)] });
  $('#reiniciar').hidden = actual === 0;
}

function irA(historia) {
  Object.assign(caidas[0], { emisor: Math.floor(historia / 48), banco: Math.floor(historia / 12) % 4 });
  Object.assign(caidas[1], { emisor: Math.floor(historia / 4) % 3, banco: historia % 4 });
  pintar();
}

// ------------------------------------------------------------------------------------------------------ el formato

function montarFormato() {
  for (const cuerpo of document.querySelectorAll('.formato tbody')) {
    const { quien, momentos } = cuerpo.dataset;
    const titulo = nodo('tr');
    titulo.append(Object.assign(nodo('th', T[quien]), { colSpan: 3, scope: 'rowgroup' }));
    const filas = Array.from({ length: Number(momentos) }, (_, i) => {
      const fila = nodo('tr');
      fila.append(Object.assign(nodo('th', T[`${quien}_${i + 1}`]), { scope: 'row' }), ...[0, 1].map((vuelta) => {
        const caja = Object.assign(document.createElement('input'), { type: 'checkbox' });
        Object.assign(caja.dataset, { quien, momento: i + 1, vuelta });
        caja.setAttribute('aria-label', `${T[`vuelta_${vuelta + 1}`]}: ${T[quien]}, ${T[`${quien}_${i + 1}`]}`);
        // Cada quien se cae una vez por vuelta: marcar otro momento quita el anterior.
        caja.addEventListener('change', () => { caidas[vuelta][quien] = caja.checked ? i + 1 : 0; pintar(); });
        const celda = nodo('td');
        const etiqueta = nodo('label');
        etiqueta.append(caja);
        celda.append(etiqueta);
        return celda;
      }));
      return fila;
    });
    cuerpo.replaceChildren(titulo, ...filas);
  }
}

// ------------------------------------------------------------------------------------------------------- los mapas

const figuras = [...document.querySelectorAll('#mapas figure')];

function montarMapas() {
  for (const figura of figuras) $('.mapa', figura).replaceChildren(...historias.courier.map(() => nodo('i')));
}

function probarTodas() {
  for (const figura of figuras) {
    const suyas = historias[figura.dataset.de];
    [...$('.mapa', figura).children].forEach((cuadro, i) => {
      cuadro.className = perdida(suyas[i]) ? 'perdida' : repetida(suyas[i]) ? 'repetida' : 'llego';
      cuadro.style.setProperty('--turno', i);
    });
    const { perdidas, repetidas } = contar(suyas);
    $('.cuantos', figura).replaceChildren(
      nodo('strong', perdidas), nodo('span', T.todas_perdidas), nodo('small', decir('todas_repetidas', { n: repetidas })));
  }
  $('#otra').hidden = false;
}

/** En pantalla chica los comprobantes quedan abajo: quien pidió ver qué pasa no tiene por qué ir a buscarlos. */
function mostrar() {
  const { top } = $('.tiras').getBoundingClientRect();
  if (top < 0 || top > innerHeight / 2) $('.tiras').scrollIntoView();
}

function otraQueSePierde() {
  const siguiente = historias.confiado.findIndex((h, i) => i > actual && perdida(h));
  irA(siguiente === -1 ? historias.confiado.findIndex(perdida) : siguiente);
  mostrar();
}

montarFormato();
montarMapas();
$('#tumbar').addEventListener('click', () => {
  irA(EL_BANCO_ANTES_DE_GUARDAR);
  mostrar();
});
$('#reiniciar').addEventListener('click', () => { irA(0); $('#tumbar').focus({ preventScroll: true }); });
$('#probar').addEventListener('click', probarTodas);
$('#otra').addEventListener('click', otraQueSePierde);
pintar(false);
for (const seccion of document.querySelectorAll('.juego, .todas')) seccion.hidden = false;
