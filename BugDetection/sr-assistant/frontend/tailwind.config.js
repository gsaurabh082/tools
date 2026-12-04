/** @type {import('tailwindcss').Config} */
// GE HealthCare palette: Compassion Purple leads; accents only to categorise or mark status.
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        brand: { DEFAULT: '#6022A6' },
        accent: { turquoise: '#45B2C5', yellow: '#F8D754', green: '#19BB7C', coral: '#F37F63' },
        line: '#E4E4E4',
        surface: '#F6F6F6',
      },
      fontFamily: {
        sans: ['"Source Sans Pro"', '"Source Sans 3"', 'Calibri', 'ui-sans-serif', 'system-ui', 'sans-serif'],
        mono: ['"Cascadia Code"', 'Consolas', 'ui-monospace', 'monospace'],
      },
    },
  },
  plugins: [],
};
