/**
 * El podio 3D del equipo de ventas: los closers que más cash trajeron, como muñecos modelados
 * para parecerse a cada uno (ver `rasgosEquipo.js`). Three.js puro; el componente que lo
 * monta es `PodioEquipo.jsx`, que se carga aparte para no engordar el resto de la app.
 */
import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';

const MEDALLA = [0xd4a520, 0xb4b4b4, 0xb87333];
const NUMERO = ['#c99a1b', '#8f8f8f', '#a8683a'];
// Dónde se para cada puesto según cuántos hay. Con tres: 2° a la izquierda, 1° al medio.
const LUGARES = { 1: [0], 2: [-0.78, 0.78], 3: [0, -1.5, 1.5] };
const ALTO = [1.0, 0.7, 0.46];

function texturaNumero(n, color) {
  const c = document.createElement('canvas');
  c.width = c.height = 256;
  const x = c.getContext('2d');
  x.fillStyle = color; x.font = '700 170px "Instrument Sans", system-ui, sans-serif';
  x.textAlign = 'center'; x.textBaseline = 'middle'; x.fillText(String(n), 128, 140);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

const malla = (geo, mat) => { const m = new THREE.Mesh(geo, mat); m.castShadow = true; m.receiveShadow = true; return m; };
const capsula = (r, l, mat) => malla(new THREE.CapsuleGeometry(r, l, 10, 24), mat);

/** La tinta de los brazos de Nick: piel con trazos oscuros. */
function texturaTatuajes(piel) {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const x = c.getContext('2d');
  x.fillStyle = piel; x.fillRect(0, 0, 128, 128);
  x.strokeStyle = 'rgba(28, 33, 42, .85)'; x.fillStyle = 'rgba(28, 33, 42, .7)'; x.lineCap = 'round';
  let n = 7;
  const azar = () => { n = (n * 9301 + 49297) % 233280; return n / 233280; };
  for (let i = 0; i < 44; i++) {
    x.lineWidth = 3 + azar() * 7;
    x.beginPath(); x.moveTo(azar() * 128, azar() * 128);
    x.quadraticCurveTo(azar() * 128, azar() * 128, azar() * 128, azar() * 128); x.stroke();
    if (i % 3 === 0) { x.beginPath(); x.arc(azar() * 128, azar() * 128, 4 + azar() * 9, 0, Math.PI * 2); x.fill(); }
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/**
 * Un closer, modelado para que se parezca a él: contextura, ropa, tono de piel, peinado,
 * cejas, ojos y boca. Sin foto: una foto pegada sobre la cabeza se ve borrosa y deformada.
 */
function personaje(p, puesto) {
  const g = new THREE.Group();
  const piel = new THREE.MeshStandardMaterial({ color: p.piel, roughness: 0.6 });
  const pelo = new THREE.MeshStandardMaterial({ color: p.pelo, roughness: 0.85 });
  const remera = new THREE.MeshStandardMaterial({ color: p.remera, roughness: 0.92 });
  const jean = new THREE.MeshStandardMaterial({ color: p.pantalon, roughness: 0.88 });
  const zapa = new THREE.MeshStandardMaterial({ color: 0xf3f1ec, roughness: 0.55 });
  const suela = new THREE.MeshStandardMaterial({ color: 0xcfc9bf, roughness: 0.8 });
  const brazo = p.tatuajes
    ? new THREE.MeshStandardMaterial({ map: texturaTatuajes(p.piel), roughness: 0.6 }) : piel;
  const w = p.ancho;
  const grueso = w > 1.05 ? 1.22 : 1;

  for (const lado of [-1, 1]) {
    const pierna = capsula(0.094 * (w > 1.05 ? 1.08 : 1), 0.6, jean);
    pierna.position.set(lado * 0.108 * w, 0.49, 0);
    g.add(pierna);
    const pie = capsula(0.072, 0.15, zapa);
    pie.rotation.x = Math.PI / 2;
    pie.scale.set(1, 1, 0.78);
    pie.position.set(lado * 0.112 * w, 0.062, 0.06);
    g.add(pie);
    const base = malla(new RoundedBoxGeometry(0.15, 0.03, 0.31, 3, 0.014), suela);
    base.position.set(lado * 0.112 * w, 0.016, 0.06);
    g.add(base);
  }
  // El torso: cadera, cintura, pecho y hombros, achatado de adelante hacia atrás.
  const perfil = [[0.001, 0.82], [0.17, 0.83], [0.205, 0.9], [0.2, 1.0], [0.195, 1.1], [0.225, 1.25], [0.245, 1.37], [0.225, 1.45], [0.13, 1.5], [0.075, 1.52], [0.001, 1.52]]
    .map(([r, y]) => new THREE.Vector2(r, y));
  const torso = malla(new THREE.LatheGeometry(perfil, 36), remera);
  torso.scale.set(w, 1, 0.66 * (w > 1.05 ? 1.1 : 1));
  g.add(torso);
  const cuello = malla(new THREE.CylinderGeometry(0.062 * grueso, 0.07 * grueso, 0.12, 20), piel);
  cuello.position.y = 1.56;
  g.add(cuello);

  // Brazos con codo: manga, antebrazo y mano.
  g.userData.brazos = [];
  for (const lado of [-1, 1]) {
    const hombro = new THREE.Group();
    hombro.position.set(lado * 0.262 * w, 1.41, 0);
    const manga = capsula(0.079 * grueso, 0.17, remera);
    manga.position.y = -0.13;
    hombro.add(manga);
    const codo = new THREE.Group();
    codo.position.y = -0.3;
    const antebrazo = capsula(0.058 * grueso, 0.2, brazo);
    antebrazo.position.y = -0.13;
    codo.add(antebrazo);
    const mano = malla(new THREE.SphereGeometry(0.068, 20, 16), piel);
    mano.scale.set(0.85, 1.15, 0.6);
    mano.position.y = -0.31;
    codo.add(mano);
    hombro.add(codo);
    g.add(hombro);
    g.userData.brazos.push({ lado, hombro, codo });
  }

  // La medalla, colgada del cuello.
  const cinta = new THREE.MeshStandardMaterial({ color: 0xb3261e, roughness: 0.75 });
  const pecho = 0.165 * (w > 1.05 ? 1.1 : 1);
  for (const lado of [-1, 1]) {
    const tira = malla(new THREE.BoxGeometry(0.036, 0.36, 0.012), cinta);
    tira.position.set(lado * 0.055, 1.33, pecho);
    tira.rotation.z = lado * 0.3;
    tira.rotation.x = -0.14;
    g.add(tira);
  }
  const oro = new THREE.MeshStandardMaterial({ color: MEDALLA[puesto], metalness: 0.75, roughness: 0.25, envMapIntensity: 2.4 });
  const disco = malla(new THREE.CylinderGeometry(0.075, 0.075, 0.02, 36), oro);
  disco.rotation.x = Math.PI / 2;
  disco.position.set(0, 1.15, pecho + 0.003);
  g.add(disco);

  // ---- La cabeza. Algo más grande que en una persona, para que la cara se lea en el podio.
  const cabeza = new THREE.Group();
  cabeza.position.y = 1.6;
  const r = 0.245;
  const AY = 1.13, AZ = 1.04;
  /** Un punto sobre la cara: `yaw` hacia los costados, `pitch` hacia arriba, `fuera` cuánto sobresale. */
  const enCara = (yaw, pitch, fuera = 1) => new THREE.Vector3(
    r * fuera * Math.sin(yaw) * Math.cos(pitch),
    r + r * AY * fuera * Math.sin(pitch),
    r * AZ * fuera * Math.cos(yaw) * Math.cos(pitch));
  const bola = (radio, mat, escala = [1, 1, 1]) => { const m = malla(new THREE.SphereGeometry(radio, 28, 20), mat); m.scale.set(...escala); return m; };

  const craneo = bola(r, piel, [1, AY, AZ]);
  craneo.geometry = new THREE.SphereGeometry(r, 56, 40);
  craneo.position.y = r;
  cabeza.add(craneo);
  for (const lado of [-1, 1]) {
    const oreja = bola(0.042, piel, [0.5, 1, 0.75]);
    oreja.position.set(lado * r * 0.99, r * 0.98, -0.01);
    cabeza.add(oreja);
  }

  // Ojos: blanco, iris y un brillo. Las cejas van del color del pelo.
  const blanco = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.25 });
  const iris = new THREE.MeshStandardMaterial({ color: p.ojos, roughness: 0.3 });
  const negro = new THREE.MeshStandardMaterial({ color: 0x0c0a09, roughness: 0.3 });
  const brillo = new THREE.MeshBasicMaterial({ color: 0xffffff });
  for (const lado of [-1, 1]) {
    const ojo = new THREE.Group();
    ojo.position.copy(enCara(lado * 0.37, 0.1, 0.935));
    ojo.rotation.y = lado * 0.3;
    ojo.add(bola(0.044, blanco, [1, 1.05, 0.55]));
    const i = bola(0.026, iris, [1, 1, 0.5]); i.position.z = 0.018; ojo.add(i);
    const pu = bola(0.013, negro, [1, 1, 0.5]); pu.position.z = 0.027; ojo.add(pu);
    const b = new THREE.Mesh(new THREE.SphereGeometry(0.0065, 10, 8), brillo); b.position.set(0.009, 0.011, 0.034); ojo.add(b);
    cabeza.add(ojo);
    // El párpado: una línea oscura arriba del ojo le da mirada.
    const parpado = new THREE.Mesh(new THREE.TorusGeometry(0.044, 0.0055, 8, 20, Math.PI * 0.86), negro);
    parpado.rotation.z = Math.PI * 0.07;
    parpado.scale.set(1, 0.78, 1);
    parpado.position.z = 0.022;
    ojo.add(parpado);

    const ceja = new THREE.Group();
    ceja.position.copy(enCara(lado * 0.38, 0.37, 1.0));
    ceja.rotation.y = lado * 0.36;
    const pelito = new THREE.Mesh(new THREE.CapsuleGeometry(0.0105 * p.cejas, 0.07, 6, 12), pelo);
    pelito.rotation.z = Math.PI / 2 + lado * 0.13;
    pelito.scale.z = 0.6;
    ceja.add(pelito);
    cabeza.add(ceja);
  }
  const nariz = bola(0.031, new THREE.MeshStandardMaterial({ color: new THREE.Color(p.piel).multiplyScalar(0.93), roughness: 0.6 }), [0.85, 1.05, 0.9]);
  nariz.position.copy(enCara(0, -0.13, 1.03));
  cabeza.add(nariz);

  // La boca: una sonrisa. La de Nick, abierta y con dientes, como en sus fotos.
  const labio = new THREE.MeshStandardMaterial({ color: 0x8a4334, roughness: 0.6 });
  const boca = new THREE.Group();
  boca.position.copy(enCara(0, -0.47, 1.0));
  boca.rotation.x = 0.42;
  const arco = Math.PI * (p.sonrisa === 'abierta' ? 0.86 : 0.62);
  const curva = new THREE.Mesh(new THREE.TorusGeometry(p.sonrisa === 'abierta' ? 0.07 : 0.062, 0.0085, 8, 28, arco), labio);
  curva.rotation.z = Math.PI + (Math.PI - arco) / 2;
  curva.position.y = p.sonrisa === 'abierta' ? 0.045 : 0.05;
  boca.add(curva);
  if (p.sonrisa === 'abierta') {
    const dientes = new THREE.Mesh(new THREE.CircleGeometry(0.064, 28, Math.PI, Math.PI), new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.3 }));
    dientes.scale.y = 0.72;
    dientes.position.set(0, 0.043, 0.004);
    boca.add(dientes);
    const arriba = new THREE.Mesh(new THREE.CapsuleGeometry(0.0085, 0.128, 6, 12), labio);
    arriba.rotation.z = Math.PI / 2;
    arriba.position.set(0, 0.045, 0.002);
    boca.add(arriba);
  }
  cabeza.add(boca);
  if (p.bigote) {
    // La sombra de bigote y barba de Cris.
    const sombra = new THREE.MeshStandardMaterial({ color: p.pelo, roughness: 0.9, transparent: true, opacity: 0.34 });
    const bigote = new THREE.Mesh(new THREE.CapsuleGeometry(0.012, 0.085, 6, 12), sombra);
    bigote.rotation.z = Math.PI / 2;
    bigote.position.copy(enCara(0, -0.3, 1.012));
    cabeza.add(bigote);
    const menton = new THREE.Mesh(new THREE.SphereGeometry(r * 1.012, 28, 16, Math.PI / 2 - 0.55, 1.1, Math.PI / 2 + 0.55, 0.5), sombra);
    menton.scale.set(1, AY, AZ);
    menton.position.y = r;
    cabeza.add(menton);
  }

  // ---- El peinado, que es lo que más distingue a cada uno.
  /** Un casquete de pelo: `hasta` cuánto baja desde la coronilla, `atras` cuánto se inclina hacia la nuca. */
  const casquete = (hasta, atras, mat = pelo, radio = 1.045) => {
    const m = malla(new THREE.SphereGeometry(r * radio, 48, 28, 0, Math.PI * 2, 0, hasta), mat);
    m.scale.set(1, AY, AZ * 1.02);
    m.position.y = r;
    m.rotation.x = -atras;
    return m;
  };
  const mechon = (radio, escala, pos, giro = [0, 0, 0]) => {
    const m = bola(r * radio, pelo, escala);
    m.position.set(pos[0] * r, pos[1] * r, pos[2] * r);
    m.rotation.set(...giro);
    return m;
  };
  const rapado = new THREE.MeshStandardMaterial({ color: p.pelo, roughness: 0.9, transparent: true, opacity: 0.62 });
  // El volumen de arriba: un elipsoide metido en la cabeza, que solo asoma por encima. Así
  // el pelo nace del cráneo en vez de quedar apoyado como una gorra.
  const volumen = (alto, ancho = 1) => mechon(1, [0.985 * ancho, alto, 0.99], [0, 1.5, -0.11]);
  if (p.peinado === 'corto') {
    // Nick: rapado a los costados, corto arriba y peinado hacia adelante.
    cabeza.add(casquete(1.7, 0.78, rapado, 1.02));
    cabeza.add(casquete(1.16, 0.5));
    cabeza.add(volumen(0.69));
    cabeza.add(mechon(0.34, [1.5, 0.42, 0.75], [0, 1.93, 0.6], [0.4, 0, 0]));
  } else if (p.peinado === 'jopo') {
    // Juampi: degradé a los costados y mucho volumen arriba, con el jopo cayendo a un lado.
    cabeza.add(casquete(1.7, 0.78, rapado, 1.02));
    cabeza.add(casquete(1.3, 0.48));
    cabeza.add(volumen(0.8));
    cabeza.add(mechon(0.5, [1.3, 0.52, 0.8], [0.16, 2.0, 0.56], [0.35, 0, -0.3]));
    cabeza.add(mechon(0.36, [1.15, 0.6, 0.7], [0.5, 1.86, 0.62], [0.25, 0, -0.7]));
  } else {
    // Cris: pelo más largo, raya al medio y dos mechones que le enmarcan la cara.
    cabeza.add(casquete(1.86, 0.42));
    for (const lado of [-1, 1]) {
      cabeza.add(mechon(0.74, [0.82, 0.5, 1.02], [lado * 0.4, 2.02, 0.22], [0, 0, -lado * 0.32]));
      cabeza.add(mechon(0.5, [0.5, 1.2, 0.62], [lado * 0.8, 1.42, 0.52], [0, 0, lado * 0.16]));
    }
    cabeza.add(mechon(0.92, [1.08, 1.0, 0.55], [0, 0.82, -0.62]));
  }
  g.add(cabeza);

  // Para tocarlo sin tener que embocarle a una pierna: una caja invisible que lo envuelve.
  const toque = new THREE.Mesh(new THREE.BoxGeometry(0.8, 2.1, 0.5),
    new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false }));
  toque.position.y = 1.05;
  g.add(toque);
  Object.assign(g.userData, { cabeza, persona: p, puesto });
  return g;
}

/** La pose de cada puesto: el 1° festeja con los dos brazos, el 2° levanta un puño, el 3° saluda. */
function posar(f, t) {
  const u = f.userData;
  for (const b of u.brazos) {
    const { lado, hombro, codo } = b;
    if (u.puesto === 0) {
      hombro.rotation.set(0, 0, lado * (2.72 + Math.sin(t * 5 + lado) * 0.08));
      codo.rotation.set(0, 0, lado * (0.22 + Math.sin(t * 5) * 0.1));
    } else if (u.puesto === 1 && lado === 1) {
      hombro.rotation.set(0, 0, 1.5 + Math.sin(t * 3) * 0.05);
      codo.rotation.set(0, 0, 1.45 + Math.sin(t * 3) * 0.12);
    } else if (u.puesto === 2 && lado === -1) {
      hombro.rotation.set(0, 0, -2.0);
      codo.rotation.set(0, 0, -0.65 + Math.sin(t * 6) * 0.28);
    } else {
      hombro.rotation.set(Math.sin(t * 1.4 + u.fase) * 0.04, 0, lado * 0.13);
      codo.rotation.set(-0.12, 0, lado * 0.06);
    }
  }
}

/**
 * Monta el podio sobre `lienzo`. `rotulos` son los elementos con el nombre de cada puesto:
 * se los mueve para que sigan a su escalón. `onElegir(i)` avisa a quién tocaron (o `null`).
 */
export function crearPodio({ caja, lienzo, rotulos, onElegir }) {
  const quieto = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const render = new THREE.WebGLRenderer({ canvas: lienzo, antialias: true, alpha: true });
  render.setPixelRatio(Math.min(devicePixelRatio, 2));
  render.shadowMap.enabled = true;
  render.shadowMap.type = THREE.PCFSoftShadowMap;
  render.toneMapping = THREE.ACESFilmicToneMapping;
  render.toneMappingExposure = 1.1;
  const escena = new THREE.Scene();
  // Luz de estudio: un ambiente suave para que la ropa y la piel no queden planas.
  const pmrem = new THREE.PMREMGenerator(render);
  const ambiente = pmrem.fromScene(new RoomEnvironment(), 0.04);
  escena.environment = ambiente.texture;
  const camara = new THREE.PerspectiveCamera(24, 2, 0.1, 100);
  const sol = new THREE.DirectionalLight(0xfff4e6, 1.65);
  sol.position.set(1.4, 7.5, 6);
  sol.castShadow = true;
  sol.shadow.mapSize.set(2048, 2048);
  Object.assign(sol.shadow.camera, { left: -5, right: 5, top: 6, bottom: -3 });
  sol.shadow.bias = -0.0003;
  sol.shadow.radius = 5;
  escena.add(sol);
  const piso = new THREE.Mesh(new THREE.PlaneGeometry(30, 30), new THREE.ShadowMaterial({ opacity: 0.2 }));
  piso.rotation.x = -Math.PI / 2;
  piso.receiveShadow = true;
  escena.add(piso);

  let figuras = [];
  let lugares = [];
  let escalones = new THREE.Group();
  escena.add(escalones);
  let sobre = null;
  let abierta = null;
  let aLaVista = true;
  let cuadroId = 0;

  const soltar = (raiz) => raiz.traverse((o) => {
    o.geometry?.dispose();
    for (const m of [].concat(o.material ?? [])) { m.map?.dispose(); m.dispose(); }
  });

  /** Arma el podio con estas personas, de la que más trajo a la que menos (hasta tres). */
  function poner(personas) {
    escena.remove(escalones);
    soltar(escalones);
    escalones = new THREE.Group();
    figuras = [];
    sobre = abierta = null;
    lugares = LUGARES[personas.length] ?? [];
    personas.forEach((p, i) => {
      const mat = new THREE.MeshStandardMaterial({ color: 0xf4f1eb, roughness: 0.5, metalness: 0.02 });
      const bloque = malla(new RoundedBoxGeometry(1.5, ALTO[i], 1.3, 5, 0.035), mat);
      bloque.position.set(lugares[i], ALTO[i] / 2, 0);
      escalones.add(bloque);
      const lado = Math.min(ALTO[i] * 0.78, 0.6);
      const num = new THREE.Mesh(new THREE.PlaneGeometry(lado, lado),
        new THREE.MeshBasicMaterial({ map: texturaNumero(i + 1, NUMERO[i]), transparent: true }));
      num.position.set(lugares[i], ALTO[i] / 2, 0.652);
      escalones.add(num);
      const f = personaje(p, i);
      f.position.set(lugares[i], ALTO[i], 0.08);
      Object.assign(f.userData, { base: ALTO[i], fase: i * 1.7, indice: i });
      escalones.add(f);
      figuras.push(f);
    });
    escena.add(escalones);
    medir();
  }

  function medir() {
    const { clientWidth: w, clientHeight: h } = caja;
    if (!w || !h) return;
    render.setSize(w, h, false);
    camara.aspect = w / h;
    // La cámara se aleja lo justo para que entre el podio a lo ancho: en el celular con
    // tres escalones más, con uno solo casi nada.
    const ancho = [0, 2.1, 3.5, 4.9][figuras.length] ?? 4.9;
    const d = Math.max(9.6, ancho / (0.425 * camara.aspect));
    camara.position.set(0, 2.2, d);
    camara.lookAt(0, 1.4, 0);
    camara.updateProjectionMatrix();
    rotular();
  }

  /** Los nombres siguen al podio: con la ficha abierta se corre a la izquierda para no taparse. */
  function rotular() {
    const w = caja.clientWidth;
    figuras.forEach((f, i) => {
      const v = new THREE.Vector3(lugares[i] + escalones.position.x, 0, 0.65).project(camara);
      if (rotulos[i]) rotulos[i].style.transform = `translateX(${((v.x + 1) / 2) * w}px) translateX(-50%)`;
    });
  }

  const rayo = new THREE.Raycaster();
  const puntero = new THREE.Vector2();
  function figuraEn(e) {
    const b = lienzo.getBoundingClientRect();
    puntero.set(((e.clientX - b.left) / b.width) * 2 - 1, -((e.clientY - b.top) / b.height) * 2 + 1);
    rayo.setFromCamera(puntero, camara);
    let o = rayo.intersectObjects(figuras, true)[0]?.object;
    while (o && !o.userData.persona) o = o.parent;
    return o ?? null;
  }
  const alMover = (e) => { sobre = figuraEn(e); lienzo.style.cursor = sobre ? 'pointer' : 'default'; };
  const alSalir = () => { sobre = null; };
  const alTocar = (e) => onElegir(figuraEn(e)?.userData.indice ?? null);
  lienzo.addEventListener('pointermove', alMover);
  lienzo.addEventListener('pointerleave', alSalir);
  lienzo.addEventListener('click', alTocar);

  const inicio = performance.now();
  function cuadro() {
    cuadroId = requestAnimationFrame(cuadro);
    // Fuera de la pantalla o con la pestaña oculta no se dibuja nada.
    if (!aLaVista || document.hidden) return;
    const t = quieto ? 0 : (performance.now() - inicio) / 1000;
    const corrido = abierta && camara.aspect > 1.7 ? -1.65 : 0;
    if (Math.abs(escalones.position.x - corrido) > 0.001) {
      escalones.position.x = THREE.MathUtils.lerp(escalones.position.x, corrido, 0.14);
      rotular();
    }
    for (const f of figuras) {
      const u = f.userData;
      const activo = f === sobre || f === abierta;
      f.scale.setScalar(THREE.MathUtils.lerp(f.scale.x, activo ? 1.07 : 1, 0.16));
      // El primero salta; los otros respiran. El elegido mira de frente.
      f.position.y = u.base + (u.puesto === 0 ? Math.abs(Math.sin(t * 2.4)) * 0.1 : Math.sin(t * 1.5 + u.fase) * 0.008);
      posar(f, t);
      u.cabeza.rotation.z = Math.sin(t * 1.9 + u.fase) * 0.035;
      u.cabeza.rotation.y = THREE.MathUtils.lerp(u.cabeza.rotation.y, activo ? 0 : Math.sin(t * 0.9 + u.fase) * 0.22, 0.1);
    }
    render.render(escena, camara);
  }

  const tamano = new ResizeObserver(medir);
  tamano.observe(caja);
  const vista = new IntersectionObserver(([e]) => { aLaVista = e.isIntersecting; });
  vista.observe(caja);
  cuadro();

  return {
    poner,
    /** A quién se le abrió la ficha (índice del podio) o `null`. */
    elegir(i) { abierta = i == null ? null : figuras[i] ?? null; },
    destruir() {
      cancelAnimationFrame(cuadroId);
      tamano.disconnect();
      vista.disconnect();
      lienzo.removeEventListener('pointermove', alMover);
      lienzo.removeEventListener('pointerleave', alSalir);
      lienzo.removeEventListener('click', alTocar);
      soltar(escena);
      ambiente.dispose();
      pmrem.dispose();
      render.dispose();
    },
  };
}
