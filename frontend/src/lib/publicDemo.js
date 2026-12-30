/* The public demo runs without an AI provider. Spotlight then matches words
   instead of answering questions, so its wording must not promise answers. */
export const isPublicDemo = import.meta.env.VITE_PUBLIC_DEMO === "true";
