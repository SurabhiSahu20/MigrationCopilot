/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        canvas: '#0A1120',
        surface: '#111C33',
        elevated: '#192744',
        'border-subtle': '#243554',
        'text-primary': '#F1F5F9',
        'text-secondary': '#94A3B8',
        'text-muted': '#94A3B8',
        'brand-teal': {
          DEFAULT: '#14B8A6',
          hover: '#0D9488',
        },
        'status-green': {
          DEFAULT: '#22C55E',
          text: '#4ADE80',
        },
        'status-amber': {
          DEFAULT: '#F59E0B',
          text: '#FBBF24',
        },
        'status-red': {
          DEFAULT: '#EF4444',
          text: '#F87171',
        },
        navy: {
          950: '#0A1120',
          900: '#111C33',
          800: '#192744',
          700: '#243554',
        },
        teal: {
          500: '#14B8A6',
          600: '#0D9488',
        },
        amber: {
          400: '#FBBF24',
          500: '#F59E0B',
        },
        red: {
          400: '#F87171',
          500: '#EF4444',
        },
        green: {
          400: '#4ADE80',
          500: '#22C55E',
        }
      },
      fontFamily: {
        sans: ['Inter Variable', '-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'sans-serif'],
        mono: ['JetBrains Mono Variable', 'Fira Code', 'ui-monospace', 'monospace'],
      },
    },
  },
  plugins: [],
}
