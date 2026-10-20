const net = require('node:net');
const {utilities} = require('./.usb/node_modules/appium-ios-device');

async function main() {
  const devices = await utilities.getConnectedDevices();
  const udid = process.argv[2] || (devices.length === 1 ? devices[0] : null);
  if (!udid || !devices.includes(udid)) {
    throw new Error('Connect one iPhone over USB or pass its device identifier');
  }
  const server = net.createServer(async (client) => {
    client.pause();
    client.on('error', () => client.destroy());
    try {
      const phone = await utilities.connectPort(udid, 8100);
      phone.on('error', () => client.destroy());
      client.on('close', () => phone.destroy());
      phone.on('close', () => client.destroy());
      client.pipe(phone).pipe(client);
      client.resume();
    } catch (error) {
      console.error(error.message);
      client.destroy();
    }
  });
  server.on('error', (error) => { console.error(error.message); process.exitCode = 1; });
  server.listen(8100, '127.0.0.1', () => console.log('USB bridge on http://127.0.0.1:8100'));
}

main().catch((error) => { console.error(error.message); process.exitCode = 1; });
