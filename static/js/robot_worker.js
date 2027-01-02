// روبوت المتاهة: runs the student's Python away from the page (so a loop that never ends can be stopped), with Pyodide
// from our own server and the same robot_world.py the tests check the levels with.
import {loadPyodide} from '/static/vendor/pyodide/pyodide.mjs';

let py = null, world = null;

async function boot() {
  py = await loadPyodide({indexURL: '/static/vendor/pyodide/'});
  const src = await (await fetch('/static/robot/robot_world.py', {cache: 'no-cache'})).text();
  py.FS.writeFile('/home/pyodide/robot_world.py', src);
  world = py.pyimport('robot_world');
}
const ready = boot().then(() => postMessage({type: 'ready'}), err => postMessage({type: 'fail', msg: String(err && err.message || err)}));

const plain = x => x && typeof x.toJs === 'function' ? x.toJs({dict_converter: Object.fromEntries, create_proxies: false}) : x;

onmessage = async ({data}) => {
  await ready;
  if (!world) return;
  try {
    if (data.type === 'run') {
      const lv = py.toPy(data.level);
      const res = world.run(lv, data.code, py.toPy(data.inputs || []));
      postMessage({type: 'result', id: data.id, res: plain(res)});
      res.destroy(); lv.destroy();
    } else if (data.type === 'key') {
      const res = world.key(data.key);
      postMessage({type: 'key', id: data.id, res: plain(res)});
      res.destroy();
    }
  } catch (err) {
    postMessage({type: 'result', id: data.id, res: {ok: false, msg: 'صار خطأ في تشغيل الكود. جرّب مرة ثانية.', runs: []}, err: String(err)});
  }
};
