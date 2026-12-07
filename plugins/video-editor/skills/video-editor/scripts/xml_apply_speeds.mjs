// Slow clips in an FCP7 XML with Premiere's own Time Remap filter (imports with the speed applied): node xml_apply_speeds.mjs seq.xml speeds.json   (speeds.json: [{"file":"C0001.MP4","speed":0.4},...]; edits seq.xml in place, run once, on a fresh xml_from_spec.py output)
// in/out/duration on a slowed clipitem are in stretched frames (source frames / speed); graphdict maps those back.
import { readFileSync, writeFileSync } from 'node:fs';
const [XML, SPEEDS] = process.argv.slice(2);
if (!XML || !SPEEDS) { console.error('usage: node xml_apply_speeds.mjs seq.xml speeds.json'); process.exit(1); }
const speeds = new Map(JSON.parse(readFileSync(SPEEDS, 'utf8')).map((s) => [s.file, s.speed]));
const param = (id, body) => `<parameter authoringApp="PremierePro"><parameterid>${id}</parameterid><name>${id}</name>${body}</parameter>`;
const kf = (when, value, flag) => `<keyframe><when>${when}</when><value>${value}</value><speedvirtualkf>TRUE</speedvirtualkf><${flag}>TRUE</${flag}></keyframe>`;
function filter(sp, dur, i, o) {
  const v = (f) => Math.round(f * sp), pct = Math.round(sp * 100);
  return `<filter><effect><name>Time Remap</name><effectid>timeremap</effectid><effectcategory>motion</effectcategory><effecttype>motion</effecttype><mediatype>video</mediatype>`
    + param('variablespeed', '<valuemin>0</valuemin><valuemax>1</valuemax><value>0</value>')
    + param('speed', `<valuemin>-100000</valuemin><valuemax>100000</valuemax><value>${pct}</value>`)
    + param('reverse', '<value>FALSE</value>') + param('frameblending', '<value>FALSE</value>')
    + param('graphdict', `<valuemin>0</valuemin><valuemax>${v(dur)}</valuemax><value>0</value>${kf(0, 0, 'speedkfstart')}${kf(i, v(i), 'speedkfin')}${kf(o, v(o), 'speedkfout')}${kf(dur, v(dur), 'speedkfend')}<interpolation><name>FCPCurve</name></interpolation>`)
    + `</effect></filter>`;
}
let done = 0;
const out = readFileSync(XML, 'utf8').replace(/<clipitem [\s\S]*?<\/clipitem>/g, (c) => {
  const name = c.match(/<name>([^<]+)<\/name>/)[1], sp = speeds.get(name); if (!sp) return c;
  const src = +c.match(/<duration>(\d+)<\/duration>/)[1], dur = Math.round(src / sp), i = +c.match(/<in>(\d+)<\/in>/)[1], o = +c.match(/<out>(\d+)<\/out>/)[1];
  if (o > dur) throw new Error(`${name}: out ${o} past stretched duration ${dur}`);
  done++;
  return c.replace(/<duration>\d+<\/duration>/, `<duration>${dur}</duration>`).replace('</clipitem>', `${filter(sp, dur, i, o)}</clipitem>`);
});
writeFileSync(XML, out); console.log('slowed clipitems', done, 'of', speeds.size, 'source files');
