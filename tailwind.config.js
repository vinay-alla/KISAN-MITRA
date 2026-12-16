// Styles are built ahead of time (`npm run build:css` writes css/tailwind.css, which is committed), so the page needs no
// script from a CDN and can run under a strict content-security policy. Rebuild after adding classes in index.html or js/.
/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './js/**/*.js'],
  theme: {
    extend: {
      fontFamily: { sans: ['Nunito', 'sans-serif'], display: ['"Baloo 2"', 'Nunito', 'sans-serif'] },
      colors: {
        background: 'hsl(44 32% 96%)',
        foreground: 'hsl(28 30% 14%)',
        card: 'hsl(42 38% 98%)',
        primary: { DEFAULT: 'hsl(142 52% 34%)', foreground: 'hsl(0 0% 100%)', light: 'hsl(142 48% 91%)', dark: 'hsl(142 55% 22%)' },
        secondary: { DEFAULT: 'hsl(28 40% 40%)', foreground: 'hsl(0 0% 100%)', light: 'hsl(30 35% 92%)' },
        accent: { DEFAULT: 'hsl(38 92% 54%)', foreground: 'hsl(28 40% 14%)', light: 'hsl(40 90% 92%)' },
        sky: { DEFAULT: 'hsl(199 70% 46%)', light: 'hsl(199 70% 93%)' },
        muted: { DEFAULT: 'hsl(43 24% 90%)', foreground: 'hsl(30 15% 42%)' },
        destructive: { DEFAULT: 'hsl(3 68% 48%)', foreground: 'hsl(0 0% 100%)' },
        border: 'hsl(32 22% 85%)',
      },
      boxShadow: {
        card: '0 1px 2px rgba(40,30,15,0.06), 0 1px 3px rgba(40,30,15,0.05)',
        soft: '0 8px 24px -8px rgba(40,60,30,0.18)',
        lift: '0 14px 32px -12px rgba(30,60,30,0.28)',
      },
      borderRadius: { xl2: '1.25rem', xl3: '1.75rem' },
    },
  },
};
