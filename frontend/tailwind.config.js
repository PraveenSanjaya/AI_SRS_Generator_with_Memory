/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#eef4ff",
          100: "#dbe7ff",
          200: "#bfd4ff",
          300: "#93b4ff",
          500: "#3b6df0",
          600: "#2551c7",
          700: "#1d3fa0",
          900: "#142a6b",
        },
      },
    },
  },
  plugins: [],
};
