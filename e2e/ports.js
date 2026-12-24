// Where the browser tests' own servers listen. KM_E2E_PORT_OFFSET moves all of them, so that two runs (say, different spec files) can go
// on at the same time: each run already has its own database schemas and message files.
const OFFSET = Number(process.env.KM_E2E_PORT_OFFSET || 0);
export const portOf = (port) => port + OFFSET;
export const at = (port, path = '/') => `http://127.0.0.1:${portOf(port)}${path}`;
