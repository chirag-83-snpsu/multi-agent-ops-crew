import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        orange: "#FF4D00",
        black: "#000000",
        white: "#FFFFFF",
      },
      fontFamily: {
        display: ["var(--font-archivo-black)", "sans-serif"],
        mono: ["var(--font-space-mono)", "monospace"],
        sans: ["var(--font-inter)", "sans-serif"],
      },
      keyframes: {
        brutalSpin: {
          "0%": { transform: "rotate(0deg)" },
          "100%": { transform: "rotate(360deg)" },
        },
        marqueeLeft: {
          "0%": { transform: "translateX(0%)" },
          "100%": { transform: "translateX(-50%)" },
        },
        marqueeRight: {
          "0%": { transform: "translateX(-50%)" },
          "100%": { transform: "translateX(0%)" },
        },
      },
      animation: {
        "brutal-spin": "brutalSpin 12s linear infinite",
        "marquee-left": "marqueeLeft 22s linear infinite",
        "marquee-right": "marqueeRight 22s linear infinite",
      },
    },
  },
  plugins: [],
};

export default config;
