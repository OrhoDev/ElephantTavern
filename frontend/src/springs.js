export const SPRING_SNAPPY = { tension: 150, friction: 20, mass: 1 }
export const SPRING_GENTLE = { tension: 280, friction: 24, mass: 1 }
/** Tight spring for press/release on interactive elements. Damped for a premium feel. */
export const SPRING_PRESS  = { tension: 240, friction: 26, mass: 1 }
/** Phone bottom sheets: quick, and clamped so a sheet never bounces past its edge. */
export const SPRING_SHEET  = { tension: 330, friction: 32, mass: 1, clamp: true }
