/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // We import maplibre-gl on the client only, but it's safe to transpile.
  transpilePackages: ['maplibre-gl', 'react-map-gl'],
  experimental: {
    // Reduce double-rendering during dev for the map.
    optimizePackageImports: ['lucide-react', '@deck.gl/core', '@deck.gl/layers'],
  },
};
export default nextConfig;
