// Modified for the self-hosted version of ModuleX.
/**
 * Motion Animation Variants Library
 * Reusable animation configurations for consistent, premium UI transitions
 */

import { Variants } from 'motion/react'

// ============================================
// TAB & PAGE TRANSITIONS
// ============================================

export const slideFromRight: Variants = {
  initial: {
    x: 24,
    opacity: 0,
    scale: 0.98
  },
  animate: {
    x: 0,
    opacity: 1,
    scale: 1,
    transition: {
      duration: 0.25,
      ease: [0.4, 0, 0.2, 1] // Custom easing for smooth feel
    }
  },
  exit: {
    x: -12,
    opacity: 0,
    scale: 0.99,
    transition: {
      duration: 0.15,
      ease: [0.4, 0, 1, 1]
    }
  }
}

export const fadeSlideUp: Variants = {
  initial: {
    y: 20,
    opacity: 0
  },
  animate: {
    y: 0,
    opacity: 1,
    transition: {
      duration: 0.3,
      ease: [0.25, 0.1, 0.25, 1]
    }
  },
  exit: {
    y: -10,
    opacity: 0,
    transition: {
      duration: 0.2,
      ease: [0.4, 0, 1, 1]
    }
  }
}

// ============================================
// CONTENT LOADING & STAGGER
// ============================================

export const staggerContainer: Variants = {
  initial: {},
  animate: {
    transition: {
      staggerChildren: 0.05,
      delayChildren: 0.02
    }
  },
  exit: {
    transition: {
      staggerChildren: 0.02,
      staggerDirection: -1
    }
  }
}

export const staggerItem: Variants = {
  initial: {
    y: 12,
    opacity: 0,
    scale: 0.95
  },
  animate: {
    y: 0,
    opacity: 1,
    scale: 1,
    transition: {
      duration: 0.3,
      ease: [0.25, 0.1, 0.25, 1]
    }
  },
  exit: {
    opacity: 0,
    scale: 0.97,
    transition: {
      duration: 0.15
    }
  }
}

// ============================================
// HEADER & TITLE ANIMATIONS
// ============================================

export const splitTextContainer: Variants = {
  initial: {},
  animate: {
    transition: {
      staggerChildren: 0.02,
      delayChildren: 0.04
    }
  }
}

export const splitTextChar: Variants = {
  initial: {
    y: 8,
    opacity: 0
  },
  animate: {
    y: 0,
    opacity: 1,
    transition: {
      duration: 0.2,
      ease: [0.33, 1, 0.68, 1]
    }
  }
}

export const morphSlide: Variants = {
  initial: {
    clipPath: 'inset(0 100% 0 0)',
    opacity: 0
  },
  animate: {
    clipPath: 'inset(0 0% 0 0)',
    opacity: 1,
    transition: {
      duration: 0.4,
      ease: [0.22, 1, 0.36, 1]
    }
  },
  exit: {
    clipPath: 'inset(0 0 0 100%)',
    opacity: 0,
    transition: {
      duration: 0.3
    }
  }
}

// ============================================
// MICRO-INTERACTIONS
// ============================================

export const hoverLift: Variants = {
  rest: {
    y: 0,
    scale: 1
  },
  hover: {
    y: -2,
    scale: 1.01,
    transition: {
      duration: 0.15,
      ease: [0.25, 0.1, 0.25, 1]
    }
  },
  tap: {
    y: 0,
    scale: 0.98,
    transition: {
      duration: 0.1
    }
  }
}

export const pressScale: Variants = {
  rest: { scale: 1 },
  hover: {
    scale: 1.02,
    transition: {
      duration: 0.15,
      ease: 'easeOut'
    }
  },
  tap: {
    scale: 0.96,
    transition: {
      type: 'spring',
      stiffness: 500,
      damping: 25
    }
  }
}
