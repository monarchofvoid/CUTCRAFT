/** @type {import('tailwindcss').Config} */
export default {
  content: [
    './index.html',
    './src/**/*.{vue,ts,tsx}',
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        // Mapped to design/tokens.css variables (single source of truth).
        // NOTE: no opacity modifiers (/50 etc.) on these — use the surface tokens instead.
        bench: 'var(--bg-1)',
        panel: 'var(--bg-2)',
        panel2: 'var(--bg-3)',
        ink: 'var(--text)',
        mute: 'var(--text-mute)',
        line: 'var(--line)',
        you: 'var(--you)',
        agent: 'var(--agent)',
        danger: 'var(--danger)',
        dark: {
          0: 'var(--bg-0)',
          1: 'var(--bg-1)',
          2: 'var(--bg-2)',
          3: 'var(--bg-3)',
          line: 'var(--line-strong)',
          text: 'var(--text)',
          mute: 'var(--text-mute)',
        },
        red: 'var(--danger)',
        blue: 'var(--agent)',
        yellow: 'var(--warn)',
        ok: 'var(--ok)',
      },
      fontFamily: {
        // No serif in the remodel: font-serif utility now resolves to Archivo too.
        serif: 'var(--font-ui)',
        sans: 'var(--font-ui)',
        mono: 'var(--font-time)',
      },
      fontSize: {
        xs: ['0.75rem', { lineHeight: '1rem' }],
        sm: ['0.875rem', { lineHeight: '1.25rem' }],
        base: ['1rem', { lineHeight: '1.5rem' }],
        lg: ['1.125rem', { lineHeight: '1.75rem' }],
        xl: ['1.25rem', { lineHeight: '1.75rem' }],
        '2xl': ['1.5rem', { lineHeight: '2rem' }],
        '3xl': ['1.875rem', { lineHeight: '2.25rem' }],
        '4xl': ['2.25rem', { lineHeight: '2.5rem' }],
      },
      spacing: {
        0: '0',
        1: '0.25rem',
        2: '0.5rem',
        3: '0.75rem',
        4: '1rem',
        5: '1.25rem',
        6: '1.5rem',
        8: '2rem',
        10: '2.5rem',
        12: '3rem',
        16: '4rem',
        20: '5rem',
        24: '6rem',
        32: '8rem',
        40: '10rem',
        48: '12rem',
        56: '14rem',
        64: '16rem',
      },
      animation: {
        'pulse-slow': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'slide-in': 'slideIn 0.3s ease-out',
        'fade-in': 'fadeIn 0.2s ease-out',
      },
      keyframes: {
        slideIn: {
          '0%': { transform: 'translateY(10px)', opacity: '0' },
          '100%': { transform: 'translateY(0)', opacity: '1' },
        },
        fadeIn: {
          '0%': { opacity: '0' },
          '100%': { opacity: '1' },
        },
      },
    },
  },
  plugins: [],
}
