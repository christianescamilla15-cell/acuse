// Corre dentro de la página (tests/test_demo.py): marca, oprime y devuelve lo que quedó a la vista.
async function visitarDemo() {
  const uno = (selector, en = document) => en.querySelector(selector);
  const texto = (selector, en) => uno(selector, en).textContent;
  const tira = (id) => [
    ...['.pago', '.sello', '.abonado'].map((parte) => texto(parte, uno(id))), uno(id).querySelectorAll('.rondas li').length,
  ];
  const poner = (vuelta, quien, momento) => document
    .querySelectorAll(`input[data-vuelta="${vuelta}"][data-quien="${quien}"]`)
    .forEach((caja) => { if (caja.checked !== (Number(caja.dataset.momento) === momento)) caja.click(); });

  for (let i = 0; i < 500 && uno('#juego').hidden && uno('#sin-historias').hidden; i += 1) {
    await new Promise((sigue) => setTimeout(sigue, 20));
  }
  const pagina = {
    idioma: document.documentElement.lang,
    textos: (await import('/textos.mjs')).TEXTOS,
    pedidos: [...document.querySelectorAll('[data-t]')].map((n) => [n.dataset.t, n.textContent]),
    secciones: [...document.querySelectorAll('main > *')].filter((n) => n.checkVisibility()).map((n) => n.id || n.className),
  };
  if (uno('#juego').hidden) return pagina;

  const caidas = [0, 1, 2].flatMap((emisor) => [0, 1, 2, 3].map((banco) => [emisor, banco]));
  pagina.historias = caidas.flatMap((primera) => caidas.map((segunda) => {
    [primera, segunda].forEach(([emisor, banco], vuelta) => { poner(vuelta, 'emisor', emisor); poner(vuelta, 'banco', banco); });
    return [tira('#confiado'), tira('#courier'), texto('#estado')];
  }));
  pagina.botones = ['#reiniciar', '#tumbar', '#probar', '#otra'].map((id) => { uno(id).click(); return texto('#confiado .sello'); });
  pagina.mapas = [...document.querySelectorAll('#mapas figure')].map((mapa) => [
    texto('.cuantos strong', mapa), texto('.cuantos small', mapa),
    ...['llego', 'perdida', 'repetida'].map((clase) => mapa.querySelectorAll(`.mapa .${clase}`).length),
  ]);
  return pagina;
}
