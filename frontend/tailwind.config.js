/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  important: true,
  theme: {
    extend: {
      colors: {
        qa: { navy: "#0b1728", blue: "#2970ff", cyan: "#3cc5c9" },
      },
    },
  },
  plugins: [],
};
