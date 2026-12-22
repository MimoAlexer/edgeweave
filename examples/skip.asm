# Demonstrate 8-bit wraparound and a forward branch.
      LOAD A, 7
      LOAD B, 0
      DEC B
      ADD A, B
      JNZ B, skip
      LOAD A, 31
skip: XOR A, 3
      HALT
