export const SPRING = { type: "spring", stiffness: 420, damping: 26 } as const;

/** How cards and headings arrive. Their parent staggers them. */
export const rise = {
  hidden: { opacity: 0, y: 34 },
  shown: { opacity: 1, y: 0, transition: { type: "spring", stiffness: 130, damping: 19 } },
} as const;
