# 1 through 23 sums to 276. A wraps to 20 before the final ADD and XOR.
      LOAD A, 0
      LOAD B, 23
loop: ADD A, B
      DEC B
      JNZ B, loop
      ADD A, 7
      XOR A, 31
      HALT
