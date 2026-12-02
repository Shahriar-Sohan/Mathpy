/** @type {import('next').NextConfig} */
// Same-origin client calls to the loopback FastAPI backend (server-side proxy).
// The browser never talks to the backend directly.
const backend = process.env.MATHMENTOR_BACKEND_ORIGIN || 'http://127.0.0.1:8010';

module.exports = {
  reactStrictMode: true,
  async rewrites() {
    return [
      {
        source: '/api/:path*',
        destination: `${backend}/api/:path*`,
      },
    ];
  },
};
