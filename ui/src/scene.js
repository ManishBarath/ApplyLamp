// The lake. Every application is one lantern; a reply makes it burn brighter.
// One full-screen shader paints sky, hills and water, then the lanterns are drawn over it, and again upside down in the water.

const HORIZON = 0.34; // height of the shoreline, from the bottom

const QUAD = `#version 300 es
in vec2 corner; out vec2 uv; void main(){ uv = corner*.5+.5; gl_Position = vec4(corner,0.,1.); }`;

const LAND = `#version 300 es
precision highp float;
in vec2 uv; out vec4 color;
uniform vec2 size; uniform float time, night, view;
const float H = ${HORIZON.toFixed(2)};
float hash(float n){ return fract(sin(n*127.1)*43758.5453); }
float hash2(vec2 p){ return fract(sin(dot(p, vec2(127.1,311.7)))*43758.5453); }
float n1(float x){ float i=floor(x), f=fract(x); f=f*f*(3.-2.*f); return mix(hash(i),hash(i+1.),f); }
float n2(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.-2.*f);
  return mix(mix(hash2(i),hash2(i+vec2(1,0)),f.x), mix(hash2(i+vec2(0,1)),hash2(i+vec2(1,1)),f.x), f.y); }
float cloud(vec2 p){ float a=0., w=.5; for(int i=0;i<4;i++){ a+=w*n2(p); p=p*2.03+7.1; w*=.5; } return a; }
float ridge(float x, float seed, float rough){ float a=0., w=.5, f=1.; for(int i=0;i<5;i++){ a+=w*n1(x*f+seed); f*=2.1; w*=rough; } return a; }

vec3 sky(vec2 p, float wide){
  float y = clamp((p.y-H)/(1.-H),0.,1.);
  vec3 nTop=vec3(.020,.052,.090), nMid=vec3(.052,.142,.196), nLow=vec3(.300,.345,.355), nGlow=vec3(.98,.50,.26);
  vec3 dTop=vec3(.470,.660,.800), dMid=vec3(.700,.825,.880), dLow=vec3(.935,.925,.880), dGlow=vec3(1.,.86,.66);
  vec3 a = mix(mix(nLow,nMid,smoothstep(0.,.34,y)), nTop, smoothstep(.26,1.,y));
  vec3 b = mix(mix(dLow,dMid,smoothstep(0.,.42,y)), dTop, smoothstep(.35,1.,y));
  float sun = exp(-pow((p.x-.36)*wide*.95,2.)*1.3);
  a = mix(a, vec3(.42,.27,.25), exp(-y*6.)*.35);
  a = mix(a, nGlow, sun*exp(-y*5.5)*.95);
  b = mix(b, dGlow, sun*exp(-y*4.5)*.75);
  vec3 c = mix(b,a,night);
  float w = cloud(vec2(p.x*wide*1.7+time*.006, p.y*7.+time*.002));
  float band = smoothstep(.48,.80,w)*smoothstep(0.,.2,y)*(1.-smoothstep(.45,.95,y));
  c = mix(c, mix(vec3(1.), vec3(.30,.36,.40)+nGlow*sun*.35, night), band*mix(.55,.26,night));
  vec2 g = vec2(p.x*wide,p.y)*150.; vec2 id=floor(g); float r=hash2(id);
  float star = step(.9865,r)*smoothstep(.5,.0,length(fract(g)-.5-(vec2(hash(r*91.),hash(r*57.))-.5)*.5));
  c += star*(.35+.65*hash(r*33.))*(.7+.3*sin(time*(1.+r*2.)+r*90.))*smoothstep(.25,.7,y)*night*(1.-band);
  return c;
}
vec3 land(vec2 p, float wide){
  vec3 c = sky(p,wide);
  float x = p.x*wide;
  for(int i=0;i<4;i++){
    float k=float(i), t=k/3.;
    float h = H + mix(.300,.024,pow(t,.75))*(-.02+1.35*ridge(x*mix(1.05,2.5,t)+k*3.7+view*mix(.01,.05,t), k*19.3+4., mix(.50,.55,t)));
    float edge = smoothstep(h+1.5/size.y,h-1.5/size.y,p.y);
    vec3 far = mix(vec3(.655,.765,.805), vec3(.135,.232,.275), night), near = mix(vec3(.205,.330,.345), vec3(.012,.034,.050), night);
    vec3 hill = mix(far,near,t);
    float mist = exp(-(p.y-H)*mix(17.,46.,t));
    hill = mix(hill, mix(vec3(.915,.925,.905), vec3(.240,.300,.310), night), mist*mix(.75,.16,t));
    c = mix(c,hill,edge);
  }
  return c;
}
void main(){
  float wide = size.x/size.y; vec2 p = uv; vec3 c;
  if(p.y>H) c = land(p,wide);
  else {
    float d = (H-p.y)/H;
    float stretch = 1./(d*.9+.045);
    float wave = n2(vec2(p.x*wide*3.2*stretch*.35+time*.10, stretch*5.+time*.55))-.5;
    float fine = n2(vec2(p.x*wide*16.*stretch*.22-time*.16, stretch*17.-time*.8))-.5;
    vec2 q = vec2(p.x+(wave*.018+fine*.007)*(.25+d), H+(H-p.y)*1.02+(wave*.030+fine*.012)*(.2+d));
    c = land(q,wide);
    c = mix(c, mix(vec3(.560,.700,.755), vec3(.016,.046,.068), night), mix(.16,.68,smoothstep(0.,1.,d)));
    c += (wave*.5+fine*.35)*mix(.05,.028,night)*(1.-d*.4);
    c = mix(mix(vec3(.86,.89,.88), vec3(.17,.20,.20), night), c, smoothstep(0.,.02,d)*.5+.5);
  }
  c += (hash2(gl_FragCoord.xy+fract(time))-.5)/210.;
  color = vec4(c,1.);
}`;

const LAMP_V = `#version 300 es
in vec2 corner; in vec4 lamp; in vec4 look; // x, y, depth, phase | glow, tint, born, hot
uniform vec2 size; uniform float time, night, mirror, shiftx, clear;
out vec2 at; out vec4 v; out float keep;
void main(){
  float d = lamp.z, tall = mix(8.,46.,d*d)*size.y/900.*(1.+look.w*.18);
  float rise = 1.-exp(-max(time-look.z,0.)*.9);
  vec2 c = vec2(lamp.x+sin(time*.11+lamp.w)*.006*(1.+d)+shiftx*mix(.002,.014,d), mix(${HORIZON.toFixed(2)}+.02, lamp.y, rise)+sin(time*.23+lamp.w*1.7)*.006*(1.+d));
  float s = mirror>.5 ? -1. : 1.;
  if(mirror>.5){ c.y = 2.*${HORIZON.toFixed(2)}-c.y*1.; c.x += sin(time*1.3+c.y*70.+lamp.w)*.0012; }
  float phone = step(size.x,size.y);
  float aside = mix(smoothstep(.46,.66,lamp.x), .22*smoothstep(.45,.7,lamp.x), phone);
  float home = mirror>.5 ? mix(.22,1.,smoothstep(.36,.52,lamp.x)) : mix(1., smoothstep(.70,.80,lamp.y), phone);
  home *= 1.-(1.-smoothstep(.09,.13,lamp.x))*smoothstep(.90,.93,lamp.y);
  keep = mix(home, aside, clear);
  at = corner*2.6; vec2 px = at*vec2(mirror>.5?1.15:1.,mirror>.5?2.9:1.)*tall*.5;
  float tilt = sin(time*.3+lamp.w)*.05; px = mat2(cos(tilt),sin(tilt),-sin(tilt),cos(tilt))*px;
  at.y *= s;
  v = vec4(look.x, look.y, d, look.w);
  gl_Position = vec4((c+px/size)*2.-1., 0., 1.);
}`;
const LAMP_F = `#version 300 es
precision highp float;
in vec2 at; in vec4 v; in float keep; out vec4 color;
uniform float night, mirror;
void main(){
  float y = at.y, w = .60+.13*(1.-pow(abs(y-.15)*.95,2.)) - .16*smoothstep(.1,-1.,y);
  float body = smoothstep(.05,-.05, max(abs(at.x)-w, abs(y)-.92+at.x*at.x*.16));
  float low = smoothstep(1.05,-.95,y);
  vec3 hot = mix(vec3(1.,.80,.46), vec3(1.,.93,.74), smoothstep(.6,1.4,v.x));
  vec3 paper = mix(vec3(.80,.27,.09), hot, pow(low,1.35)*clamp(.55+v.x*.45,0.,1.));
  paper += vec3(1.,.72,.36)*exp(-dot(at-vec2(0.,-.62),at-vec2(0.,-.62))*3.2)*.55*min(v.x,1.3);
  paper *= .90+.10*cos(at.x/w*1.35);
  vec3 cold = mix(vec3(.16,.22,.26), vec3(.36,.41,.43), low);
  paper = mix(paper, cold, v.y);
  vec3 dayPaper = mix(vec3(.80,.30,.16), vec3(.97,.66,.36), low)*(.86+.14*cos(at.x/w*1.4));
  dayPaper = mix(dayPaper, vec3(1.,.80,.42), smoothstep(.8,1.3,v.x)*.6);
  dayPaper = mix(mix(dayPaper, vec3(.62,.68,.70), v.y), vec3(.80,.86,.87), (1.-v.z)*.42);
  vec3 c = mix(dayPaper,paper*mix(.62,1.,v.z*.6+.4),night);
  float r = length(at*vec2(1.,.9));
  float halo = (exp(-r*r*1.05)*.55+exp(-r*1.9)*.38)*smoothstep(2.6,1.6,r)*v.x*(1.-v.y)*night;
  float ring = v.w*(1.-mirror)*smoothstep(.10,.0,abs(max(abs(at.x)-w,abs(y)-.92)-.22));
  float streak = exp(-at.x*at.x*2.6-at.y*at.y*.62)*mirror;
  float a = body*(1.-mirror)*.97 + streak*mix(.30,.10,night)*(1.-v.y*.6);
  vec3 glow = vec3(1.,.50,.19)*(halo*(1.-mirror)*.62 + streak*night*(1.-v.y)*min(v.x,1.3)*.52);
  color = vec4(c*a+glow+vec3(1.,.95,.85)*ring*.9, a+ring*.9)*keep;
}`;

const spread = n => { const x = Math.sin(n * 127.1 + 11.7) * 43758.5453; return x - Math.floor(x); };

function shader(gl, vs, fs) {
  const prog = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
    const s = gl.createShader(type);
    gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    gl.attachShader(prog, s);
  }
  gl.linkProgram(prog);
  const at = new Map();
  return {prog, u: name => at.get(name) ?? at.set(name, gl.getUniformLocation(prog, name)).get(name)};
}

export function createScene(canvas, {still = false} = {}) {
  const gl = canvas.getContext("webgl2", {antialias: false, alpha: false, powerPreference: "low-power"});
  if (!gl) return null;
  const land = shader(gl, QUAD, LAND), lamp = shader(gl, LAMP_V, LAMP_F);
  const corners = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, corners);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const quad = gl.createVertexArray();
  gl.bindVertexArray(quad);
  let loc = gl.getAttribLocation(land.prog, "corner");
  gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const lamps = gl.createVertexArray(), stock = gl.createBuffer();
  gl.bindVertexArray(lamps);
  loc = gl.getAttribLocation(lamp.prog, "corner");
  gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  gl.bindBuffer(gl.ARRAY_BUFFER, stock);
  for (const [name, offset] of [["lamp", 0], ["look", 16]]) {
    loc = gl.getAttribLocation(lamp.prog, name);
    gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 4, gl.FLOAT, false, 32, offset); gl.vertexAttribDivisor(loc, 1);
  }
  gl.bindVertexArray(null);

  const began = performance.now() - 40000, clock = () => still ? 40 : (performance.now() - began) / 1000;
  let list = [], values = new Float32Array(0), night = null, goal = 1, clear = 0, wantClear = 0, shift = 0, wantShift = 0, frame = 0, seen = true, hot = -1, last = 0, quality = 1, slow = 0;

  // Small, far lanterns fill the sky. The big, near ones keep clear of the words and the card.
  function place(id, n) {
    let h = 7; for (const c of String(id)) h = (h * 31 + c.charCodeAt(0)) % 1e6;
    const a = spread(h), b = spread(h + 1), c = spread(h + 2), depth = n < 7 ? .74 + b * .26 : Math.pow(c, 1.9) * .62;
    const x = n < 7 ? .07 + ((n * .618 + .09) % 1) * .55 : .015 + a * .97;
    const y = n < 7 ? .70 + spread(h + 3) * .19 : HORIZON + .13 + Math.pow(spread(h + 4), .8) * .50;
    return [x, y, depth, spread(h + 5) * 6.28];
  }
  const GLOW = {offer: 1.7, interview: 1.6, assessment: 1.3, replied: 1.2, rejected: .15};
  function set(items) {
    const old = new Map(list.map(l => [l.id, l]));
    const ranked = [...items].sort((a, b) => (GLOW[b.status] ?? .7) - (GLOW[a.status] ?? .7)).slice(0, 420);
    list = ranked.map((it, n) => {
      const before = old.get(it.id);
      return {...it, at: before?.at || place(it.id, n), glow: GLOW[it.status] ?? .7, cold: it.status === "rejected" ? 1 : 0, born: before?.born ?? (old.size ? clock() : -99)};
    }).concat(list.filter(l => l.passing)).sort((a, b) => a.at[2] - b.at[2]);
    fillStock();
  }
  function fillStock() {
    values = new Float32Array(list.length * 8);
    list.forEach((l, i) => values.set([...l.at, l.glow, l.cold, l.born, i === hot ? 1 : 0], i * 8));
    gl.bindBuffer(gl.ARRAY_BUFFER, stock);
    gl.bufferData(gl.ARRAY_BUFFER, values, gl.DYNAMIC_DRAW);
    if (still) draw();
  }
  function launch(x = .75) {
    const id = "new" + performance.now();
    list.push({id, at: [x, 1.3, .72, Math.random() * 6], glow: 1.2, cold: 0, born: clock(), passing: true});
    fillStock();
    // It rises out of view: only real applications stay.
    setTimeout(() => { list = list.filter(l => l.id !== id); fillStock(); }, 9000);
  }
  function size() {
    const scale = Math.min(devicePixelRatio || 1, 1.5) * quality, w = Math.round(canvas.clientWidth * scale), h = Math.round(canvas.clientHeight * scale);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  }
  function draw() {
    size();
    const t = clock();
    night = night === null || still ? goal : night + (goal - night) * .035;
    shift += (wantShift - shift) * .05;
    clear = still ? wantClear : clear + (wantClear - clear) * .08;
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.disable(gl.BLEND);
    gl.useProgram(land.prog); gl.bindVertexArray(quad);
    gl.uniform2f(land.u("size"), canvas.width, canvas.height);
    gl.uniform1f(land.u("time"), t); gl.uniform1f(land.u("night"), night); gl.uniform1f(land.u("view"), shift);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    if (!list.length) return;
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(lamp.prog); gl.bindVertexArray(lamps);
    gl.uniform2f(lamp.u("size"), canvas.width, canvas.height);
    gl.uniform1f(lamp.u("time"), t); gl.uniform1f(lamp.u("night"), night); gl.uniform1f(lamp.u("shiftx"), shift); gl.uniform1f(lamp.u("clear"), clear);
    for (const mirror of [1, 0]) { gl.uniform1f(lamp.u("mirror"), mirror); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, list.length); }
  }
  function loop(now) {
    frame = requestAnimationFrame(loop);
    if (!seen || document.hidden || now - last < 15) return;
    // A machine that cannot keep up gets fewer pixels, not fewer frames.
    const gap = now - last; if (gap < 250) slow += gap > 27 ? 1 : slow > 0 ? -1 : 0;
    if (slow > 45 && quality > .4) { quality *= .72; slow = 0; }
    last = now; draw();
  }
  if (!still) frame = requestAnimationFrame(loop);
  const watch = new IntersectionObserver(([e]) => { seen = e.isIntersecting; }); watch.observe(canvas);
  const resized = new ResizeObserver(() => draw()); resized.observe(canvas);

  return {
    set, launch,
    night(on) { goal = on ? 1 : 0; if (still) draw(); },
    // Other pages put a title on the left, so the lanterns there step aside.
    clear(on) { wantClear = on ? 1 : 0; if (still) draw(); },
    lean(x) { if (!still) wantShift = x; },
    // The nearest lantern to a point in the canvas, in CSS pixels.
    find(px, py) {
      const w = canvas.clientWidth, h = canvas.clientHeight, t = clock(); let best = -1, near = 1e9;
      list.forEach((l, i) => {
        if (l.passing) return;
        const [x, y, d, ph] = l.at, cx = (x + Math.sin(t * .11 + ph) * .006 * (1 + d) + shift * (.002 + .012 * d)) * w, cy = (1 - y - Math.sin(t * .23 + ph * 1.7) * .006 * (1 + d)) * h;
        const reach = Math.max(13, (8 + 38 * d * d) * h / 900 * .62), dist = Math.hypot(px - cx, py - cy);
        if (dist < reach && dist < near) { near = dist; best = i; list[i].spot = [cx, cy]; }
      });
      if (best !== hot) { hot = best; fillStock(); }
      return best < 0 ? null : list[best];
    },
    stop() { cancelAnimationFrame(frame); watch.disconnect(); resized.disconnect(); },
  };
}
