precision highp float;
varying vec2 vPortrait;
#ifdef VOLUME
varying float vLight;
#endif
uniform sampler2D portrait, shapes, motion;
uniform vec3 crop;
uniform vec4 eyes;
uniform vec4 mouth;
uniform vec4 head;
uniform vec4 attention;
uniform vec4 body;
uniform vec4 shoulder;
uniform vec4 expression;
uniform float male;
#ifdef MULTIVIEW
uniform sampler2D obliqueView;
uniform float viewTurn;
varying float vRim;
varying vec2 vOblique;
#endif

float falloff(vec2 p, vec2 radius) {
  vec2 norm = p / radius;
  return 1. - smoothstep(.16, 1., dot(norm, norm));
}

vec2 rotateAt(vec2 p, vec2 joint, float angle) {
  float c = cos(angle);
  float s = sin(angle);
  return joint + mat2(c,s,-s,c) * (p-joint);
}

// 13 张 128×128 的反向光流。先对齐唇缘和眼睑，再过渡到下一姿态。
vec2 flow(float tile, vec2 p) {
  vec2 coord = clamp(p / 512., .004, .996);
  vec4 sampleFlow = texture2D(motion, vec2(coord.x, (tile + coord.y)/13.));
#ifdef VOLUME
  vec2 bytes = sampleFlow.rg;
#else
  vec2 bytes = sampleFlow.ra;
#endif
  return (bytes * 255. - 128.) / (tile > 11.5 ? 3. : 6.);
}

vec3 frameAt(float tile, vec2 p) {
  vec2 local = clamp((p - vec2(128.,136.)) / vec2(256.,288.), .003, .997);
  vec2 cell = vec2(mod(tile,4.),floor(tile/4.));
  return texture2D(shapes,(cell + local) / vec2(4.,3.)).rgb;
}

vec3 morph(float a, float b, float progress, vec2 p) {
  vec2 shift = flow(b,p) - flow(a,p);
  return mix(frameAt(a,p+progress*shift), frameAt(b,p-(1.-progress)*shift), progress);
}

vec2 iris(vec2 p, vec2 center, vec2 offset) {
  vec2 d = p-center;
  float weight = falloff(d,vec2(26.,11.8));
  return p - offset * weight;
}

vec2 arm(vec2 p) {
  // 先生的手掌贴近肩头，活动余量比才女向外伸出的手小。
  vec2 wrist = mix(vec2(869.,894.),vec2(262.,1086.),male);
  float reach = mix(1.,.65,male);
  float relax = body.z * reach;
  float beat = body.w * reach;
  vec2 shift = mix(vec2(-36.,143.),vec2(6.,120.),male)*relax;
  shift += vec2(mix(8.,-12.,male),-64.)*beat;

  // 按原图肩线限定动作范围。先生从外肩沿斜线过渡到领口，过渡带随手掌下移而变宽。
  float shoulderLine = 910. - 218.*smoothstep(38.,300.,p.x) + 100.*smoothstep(310.,480.,p.x);
  float sleeve = smoothstep(72.,218.,p.x) * (1.-smoothstep(461.,677.,p.x));
  float maleArm = sleeve * smoothstep(shoulderLine,shoulderLine+194.+.85*shift.y,p.y);
  // 才女的手在肩外侧，从肘部向右过渡到手腕。
  float femaleArm = smoothstep(712.,850.,p.x) * smoothstep(410.,755.,p.y);
  float armWeight = mix(femaleArm,maleArm,male);
  float below = 1.-smoothstep(mix(983.,1150.,male) + shift.y*.64,1430.,p.y);
  vec2 q = p - shift * (armWeight * below);
  float wristWeight = armWeight * (1.-smoothstep(wrist.y-12.,wrist.y+168.,q.y));
  float angle = (relax*mix(-.25,-.155,male) + shoulder.y*.115*reach)*wristWeight;
  q = rotateAt(q,wrist,angle);
  vec2 fingertips = mix(vec2(1044.,793.),vec2(442.,983.),male);
  q.y += (beat*6. - 7.*relax)*falloff(q-fingertips,vec2(109.,129.));
  return q;
}

void main() {
  vec2 size = vec2(1122.,1402.);
  vec2 p = vPortrait * size;
#ifndef VOLUME
  // 为帽顶前倾和抬头留出空间。
  p = (p-vec2(561.,1402.))*(1.+.019*male)+vec2(561.,1402.);
  vec2 center = crop.xy + vec2(256.,252.)*crop.z;
  float upper = 1. - smoothstep(714.,1365.,p.y);
  float neck = 1. - smoothstep(center.y+104.,center.y+337.,p.y);
  p.x -= body.x * upper;
  p.y += body.y * upper;
  float cape = falloff(p-vec2(550.,777.),vec2(780.,429.));
  p.y += (p.x-550.) * (.022*shoulder.x + .028*body.w*(1.-2.*male)) * cape;
  p = arm(p);
  p = rotateAt(p,center+vec2(0.,198.),head.y*neck);
  p -= vec2(head.x*10.,head.z)*neck;
  p = center + (p-center)/(1.+head.w*neck);
#endif

  vec2 local = (p-crop.xy)/crop.z;
  if (local.x > 0. && local.x < 512. && local.y > 0. && local.y < 512.) {
#ifndef VOLUME
    float fade = falloff(local-vec2(256.,260.),vec2(254.,254.));
    local += flow(12.,local)*head.x*fade;
    // 开口时下巴随下唇下移，鼻梁保持稳定。
    local.y -= mouth.w * smoothstep(351.,403.,local.y) * fade * 8.;
#endif
    vec2 eyeMove = attention.xy*(1.-attention.z);
    // 笑时上提颧部，保持唇心和鼻梁不动。
    vec2 cheek = vec2(abs(local.x-256.)-74.,local.y-276.);
    local.y += expression.x*3.2*falloff(cheek,vec2(48.,62.));
    local = iris(iris(local,eyes.xy,eyeMove),eyes.zw,eyeMove);
    p = crop.xy + local*crop.z;
  }
  if (p.y < 0. || p.x < 0. || p.x > size.x) discard;
  vec4 pixel = texture2D(portrait,p/size);
  if (local.x > 130. && local.x < 382. && local.y > 138. && local.y < 422.) {
    vec2 lipCenter = mix(vec2(256.,349.), vec2(256.,341.),male);
    float mask = falloff(local - lipCenter,vec2(93.,65.));
    if (mask > 0.) {
      vec3 phoneme = morph(mouth.x,mouth.y,mouth.z,local);
      float corner = smoothstep(26.,55.,abs(local.x-256.));
      vec3 warm = frameAt(7.,local);
      phoneme = mix(phoneme,warm,expression.x * mix(1.,corner,expression.z));
      pixel.rgb = mix(pixel.rgb,phoneme,mask);
    }
    vec2 midpoint = (eyes.xy+eyes.zw)*.5;
    vec2 offset = local - midpoint;
    float eyeMask = falloff(vec2(abs(offset.x)-52.,offset.y),vec2(65.,46.));
    if (eyeMask > 0. && attention.z > .001) {
      float blink = attention.z * 2.;
      float from = blink > 1. ? 9. : 0.;
      float to = blink > 1. ? 10. : 9.;
      vec3 lids = morph(from,to,blink > 1. ? blink - 1. : blink,local);
      pixel.rgb = mix(pixel.rgb,lids,eyeMask*smoothstep(0.,.29,blink));
    }
    float brow = falloff(vec2(abs(offset.x)-54.,offset.y+34.),vec2(61.,32.));
    if (brow > 0.) {
      pixel.rgb = mix(pixel.rgb,morph(0.,11.,expression.y,local),brow);
    }
  }
#if defined(MULTIVIEW) && !defined(WING)
  // 转头露出鬓角和近侧脸颊，鼻翼与鼻梁随角度换到斜面原画。
  // 眼睑和唇部留给上面的表情与口型。
  vec4 temple = texture2D(obliqueView,vOblique/1254.);
  float reveal = smoothstep(0.,.58,viewTurn);
  float ear = (1.-smoothstep(427.,471.,p.x))*smoothstep(252.,347.,p.y);
  float cheek = (1.-smoothstep(450.,515.,p.x))*smoothstep(390.,425.,p.y)*(1.-smoothstep(452.,487.,p.y));
  float nose = (1.-smoothstep(33.,61.,abs(p.x-556.)))*smoothstep(384.,416.,p.y)*(1.-smoothstep(466.,483.,p.y));
  float extent = max(ear,max(.78*cheek,nose))*reveal;
  float alpha = mix(pixel.a,temple.a,extent);
  pixel.rgb = mix(pixel.rgb,temple.rgb,extent*temple.a/max(alpha,.001));
  pixel.a = alpha;
  // 远耳逐渐藏到脸的轮廓后，沿着下颌收边。
  float silhouette = 709.-reveal*(50.+.0027*(p.y-407.)*(p.y-407.));
  float occlusion = smoothstep(310.,371.,p.y)*(1.-smoothstep(450.,518.,p.y));
  pixel.a *= 1.-smoothstep(silhouette-6.,silhouette,p.x)*occlusion;
#endif
#ifdef VOLUME
  pixel.rgb *= vLight;
  #if defined(MULTIVIEW) && !defined(WING)
    pixel.a = smoothstep(.06,.94,pixel.a);
    float jawline = smoothstep(460.,488.,p.y)*(1.-smoothstep(542.,569.,p.y));
    pixel.a *= 1.-.89*jawline*(1.-smoothstep(0.,24.,vRim));
  #else
    if (pixel.a < .48) discard;
    pixel.a = 1.;
  #endif
#endif
  gl_FragColor = pixel;
}
