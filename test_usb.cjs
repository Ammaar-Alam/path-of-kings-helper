const assert = require('node:assert/strict');
const {EventEmitter} = require('node:events');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');

async function bridge(types) {
  let accept;
  let selected;
  const sockets = [];
  class Socket extends EventEmitter {
    pause() {}
    resume() {}
    pipe(destination) { return destination; }
    destroy() {
      if (this.destroyed) return;
      this.destroyed = true;
      this.emit('close');
    }
  }
  class Usbmux {
    constructor(socket) { this.socket = socket; }
    async listDevices() {
      return types.map((type, index) => ({Properties: {SerialNumber: 'paired-phone', ConnectionType: type, DeviceID: index + 1}}));
    }
    async connect(id) { selected = id; return this.socket; }
    close() { this.socket.destroy(); }
  }
  const net = {
    createConnection() { const socket = new Socket(); sockets.push(socket); return socket; },
    createServer(handler) { accept = handler; return {on() {}, listen() {}}; },
  };
  const errors = [];
  vm.runInNewContext(fs.readFileSync(`${__dirname}/usb.cjs`, 'utf8'), {
    require: name => name === 'node:net' ? net : {Usbmux},
    process: {argv: ['node', 'usb.cjs', 'paired-phone']},
    console: {log() {}, error(message) { errors.push(message); }},
  });
  await new Promise(resolve => setImmediate(resolve));
  return {accept, client: new Socket(), sockets, errors, selected: () => selected};
}

test('bridge selects the cable even when the network device is listed first', async () => {
  const b = await bridge(['Network', 'USB']);
  await b.accept(b.client);
  assert.equal(b.selected(), 2);
  b.client.destroy();
  assert.equal(b.sockets.at(-1).destroyed, true);
});

test('bridge rejects network-only devices and closes the upstream socket', async () => {
  const b = await bridge(['Network']);
  await b.accept(b.client);
  assert.equal(b.selected(), undefined);
  assert.match(b.errors[0], /not connected over USB/);
  assert.equal(b.sockets.at(-1).destroyed, true);
});

test('client closing during USB setup does not leak a phone connection', async () => {
  const b = await bridge(['USB']);
  const pending = b.accept(b.client);
  b.client.destroy();
  await pending;
  assert.equal(b.selected(), undefined);
  assert.equal(b.sockets.at(-1).destroyed, true);
});
