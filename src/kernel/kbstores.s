*---------------------------------------------------------------
* kbstores.s -- the STUB twin of kbstore.s (docs/KBANK.md,
* KSPACE3 sec 5), put by every kernel manifest except
* src/test/playtest.s. Syscall 27 is a REAL dispatch slot that
* answers ERR_NOSYS (the shape procdevs.s PRC_DEVLIST uses); the
* two hooks PRC_INIT and PRC_REAP_ONE call are bare returns.
*---------------------------------------------------------------
PRC_BSTORE  lda   #ERR_NOSYS
            jsr   PRC_FAIL_A
            rts
KBS_INIT    rts
KBS_FREEALL rts
