const net = require('node:net');
const {Usbmux} = require('./.usb/node_modules/appium-ios-device');

async function main() {
  const udid = process.argv[2];
  if (!udid) {
    throw new Error('Pass the paired iPhone device identifier');
  }
  const server = net.createServer(async (client) => {
    client.pause();
    client.on('error', () => client.destroy());
    const upstream = net.createConnection('/var/run/usbmuxd');
    client.on('close', () => upstream.destroy());
    upstream.on('error', () => client.destroy());
    try {
      const mux = new Usbmux(upstream);
      const devices = await mux.listDevices();
      if (client.destroyed) return;
      const device = devices.find(d => d.Properties.SerialNumber === udid && d.Properties.ConnectionType === 'USB');
      if (!device) throw new Error('iPhone is not connected over USB; reconnect the cable and unlock it');
      const phone = await mux.connect(device.Properties.DeviceID, 8100);
      if (client.destroyed) { phone.destroy(); return; }
      phone.on('error', () => client.destroy());
      phone.on('close', () => client.destroy());
      client.pipe(phone).pipe(client);
      client.resume();
    } catch (error) {
      if (!client.destroyed) console.error(error.message);
      upstream.destroy();
      client.destroy();
    }
  });
  server.on('error', (error) => { console.error(error.message); process.exitCode = 1; });
  server.listen(8100, '127.0.0.1', () => console.log('USB bridge on http://127.0.0.1:8100'));
}

main().catch((error) => { console.error(error.message); process.exitCode = 1; });
