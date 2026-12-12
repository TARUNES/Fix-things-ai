// ShopFloor Voice · 3D voice orb (three.js, vendored locally, MIT).
// Reads #orb's data-state and --level, which app.js already sets. If WebGL is
// missing, the CSS orb stays as it is.
import * as THREE from "/static/vendor/three/three.module.min.js";

const host = document.getElementById("orb");
const canvas = document.createElement("canvas");
canvas.className = "orb-gl";
canvas.setAttribute("aria-hidden", "true");

let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "low-power" });
} catch {
  renderer = null;
}

if (host && renderer) {
  host.prepend(canvas);
  host.classList.add("gl");
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setClearColor(0x000000, 0);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 20);
  camera.position.z = 5.3;

  // 3D simplex noise (Ashima Arts / Stefan Gustavson, MIT).
  const NOISE = `
    vec3 m289(vec3 x){return x-floor(x*(1./289.))*289.;}
    vec4 m289(vec4 x){return x-floor(x*(1./289.))*289.;}
    vec4 perm(vec4 x){return m289(((x*34.)+1.)*x);}
    vec4 tis(vec4 r){return 1.79284291400159-.85373472095314*r;}
    float snoise(vec3 v){
      const vec2 C=vec2(1./6.,1./3.); const vec4 D=vec4(0.,.5,1.,2.);
      vec3 i=floor(v+dot(v,C.yyy)); vec3 x0=v-i+dot(i,C.xxx);
      vec3 g=step(x0.yzx,x0.xyz); vec3 l=1.-g; vec3 i1=min(g.xyz,l.zxy); vec3 i2=max(g.xyz,l.zxy);
      vec3 x1=x0-i1+C.xxx; vec3 x2=x0-i2+C.yyy; vec3 x3=x0-D.yyy;
      i=m289(i);
      vec4 p=perm(perm(perm(i.z+vec4(0.,i1.z,i2.z,1.))+i.y+vec4(0.,i1.y,i2.y,1.))+i.x+vec4(0.,i1.x,i2.x,1.));
      float n_=.142857142857; vec3 ns=n_*D.wyz-D.xzx;
      vec4 j=p-49.*floor(p*ns.z*ns.z); vec4 x_=floor(j*ns.z); vec4 y_=floor(j-7.*x_);
      vec4 x=x_*ns.x+ns.yyyy; vec4 y=y_*ns.x+ns.yyyy; vec4 h=1.-abs(x)-abs(y);
      vec4 b0=vec4(x.xy,y.xy); vec4 b1=vec4(x.zw,y.zw);
      vec4 s0=floor(b0)*2.+1.; vec4 s1=floor(b1)*2.+1.; vec4 sh=-step(h,vec4(0.));
      vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy; vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
      vec3 p0=vec3(a0.xy,h.x); vec3 p1=vec3(a0.zw,h.y); vec3 p2=vec3(a1.xy,h.z); vec3 p3=vec3(a1.zw,h.w);
      vec4 norm=tis(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
      p0*=norm.x; p1*=norm.y; p2*=norm.z; p3*=norm.w;
      vec4 m=max(.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.); m=m*m;
      return 42.*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
    }`;

  const uniforms = {
    uTime: { value: 0 },
    uAmp: { value: 0.08 },
    uHot: { value: 0 },
    uDim: { value: 0 },
  };

  const material = new THREE.ShaderMaterial({
    uniforms,
    transparent: true,
    vertexShader: `${NOISE}
      uniform float uTime; uniform float uAmp;
      varying vec3 vN; varying vec3 vView; varying float vD;
      void main(){
        float d = snoise(normal*1.1 + vec3(uTime*.3)) * .75 + snoise(normal*2.2 - vec3(uTime*.45)) * .25;
        vD = d;
        vec3 p = position + normal * d * uAmp;
        vec4 mv = modelViewMatrix * vec4(p, 1.);
        vN = normalize(normalMatrix * normal);
        vView = normalize(-mv.xyz);
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: `
      uniform float uTime; uniform float uHot; uniform float uDim;
      varying vec3 vN; varying vec3 vView; varying float vD;
      void main(){
        vec3 violet = vec3(.545,.361,.965), blue = vec3(.220,.741,.973);
        vec3 orange = vec3(.984,.573,.235), pink = vec3(.941,.671,.988);
        float t = vN.y*.5+.5 + vD*.12 + sin(uTime*.4)*.08;
        vec3 col = mix(blue, violet, smoothstep(.15,.6,t));
        col = mix(col, orange, smoothstep(.55,.95,t) * (.6 + .4*sin(uTime*.3 + vN.x*2.)));
        col = mix(col, pink, smoothstep(.2,.9,vN.x*.5+.5) * .18);
        vec3 red = vec3(.937,.267,.267);
        col = mix(col, mix(red, orange, t), uHot);
        float ndv = clamp(dot(normalize(vN), normalize(vView)), 0., 1.);
        float fres = pow(1. - ndv, 2.2);
        float core = .10 + .30*pow(ndv, 2.);
        vec3 c = col * (core + fres*1.15) + vec3(1.)*pow(fres, 8.)*.12;
        c *= mix(1., .6, uDim);
        gl_FragColor = vec4(c, 1.);
      }`,
  });

  const mesh = new THREE.Mesh(new THREE.IcosahedronGeometry(1, 48), material);
  scene.add(mesh);

  const STATES = {
    idle: { amp: 0.035, speed: 0.5, dim: 0.35 },
    listening: { amp: 0.08, speed: 1.0, dim: 0 },
    thinking: { amp: 0.06, speed: 2.2, dim: 0.1 },
    speaking: { amp: 0.12, speed: 1.4, dim: 0 },
    reconnecting: { amp: 0.03, speed: 0.4, dim: 0.5 },
    hazard: { amp: 0.14, speed: 2.6, dim: 0 },
  };
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function resize() {
    const r = host.getBoundingClientRect();
    const s = Math.max(1, Math.round(Math.min(r.width, r.height) * 1.3));
    renderer.setSize(s, s, false);
  }
  new ResizeObserver(resize).observe(host);
  resize();

  let last = performance.now();
  let time = 0;
  let amp = 0.035;
  let speed = 0.5;
  function frame(now) {
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    if (!document.hidden) {
      const state = STATES[host.dataset.state] || STATES.idle;
      const level = parseFloat(host.style.getPropertyValue("--level")) || 0;
      const k = 1 - Math.exp(-dt * 6);
      amp += (state.amp + level * 0.18 - amp) * k;
      speed += (state.speed + level * 2 - speed) * k;
      uniforms.uDim.value += (state.dim - uniforms.uDim.value) * k;
      uniforms.uHot.value += ((host.dataset.state === "hazard" ? 1 : 0) - uniforms.uHot.value) * k;
      time += dt * (reduced ? 0.15 : speed);
      uniforms.uTime.value = time;
      uniforms.uAmp.value = reduced ? 0.03 : amp;
      mesh.rotation.y = time * 0.25;
      mesh.rotation.x = Math.sin(time * 0.2) * 0.25;
      renderer.render(scene, camera);
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

  canvas.addEventListener("webglcontextlost", (e) => {
    e.preventDefault();
    host.classList.remove("gl");
  });
  canvas.addEventListener("webglcontextrestored", () => host.classList.add("gl"));
}
