// Runs the built tree-app for the desktop app (argv[2] is its server.js). Like
// backend/serve.py, it stops when the app that holds the other end of stdin goes away.
process.stdin.on("end", () => process.exit(0));
process.stdin.on("error", () => process.exit(0));
process.stdin.resume();
require(process.argv[2]);
