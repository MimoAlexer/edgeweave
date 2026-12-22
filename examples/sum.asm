# Assemble the program built into sum_cpu.ew.
      LOAD A, 0
      LOAD B, 6
loop: ADD A, B
      DEC B
      JNZ B, loop
      HALT
