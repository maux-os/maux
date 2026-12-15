*---------------------------------------------------------------
* mkfifo.s -- MKFIFO: make a FIFO NODE (docs/FIFO-1.md sec 2).
* A node is a file of ProDOS type $F1, aux type $F1F0 and EOF 0
* (FIFO_FTYPE / FIFO_ATYPE, sc.file.equ); the KERNEL recognises
* it when it is opened (procfile4.s FIFO_DETECT), so making one
* is nothing but a CREATE with those two fields -- the same
* composition creat.s makes for an ordinary file, MINUS the OPEN
* and the SET_EOF: a node is never opened here (that would bind
* a reader or a writer and wait).
*
* IN:  PTR1 = MLI count-prefixed pathname.
* OUT: carry clear, the node exists. Carry set, A = the CREATE's
*      errno ($47 duplicate name, a bad path, a locked or full
*      volume, ...); nothing was made.
* The access byte is the unlocked $C3 liba CREAT uses (there
* is no mode model, docs/ANACHRONISMS.md W2). The cells are
* creat.s's CR8_C* in libabss.s. CLOBBERS: A, X.
*---------------------------------------------------------------
MKFIFO      lda   PTR1
            sta   CR8_CPATH
            lda   PTR1+1
            sta   CR8_CPATH+1
            lda   #PCOUNT_CREATE
            sta   CR8_CPARM
            lda   #ACCESS_UNLKD
            sta   CR8_CACC
            lda   #FIFO_FTYPE
            sta   CR8_CTYP
            lda   #<FIFO_ATYPE
            sta   CR8_CAUX
            lda   #>FIFO_ATYPE
            sta   CR8_CAUX+1
            lda   #STYP_SEEDLING
            sta   CR8_CSTY
            stz   CR8_CDAT
            stz   CR8_CDAT+1
            stz   CR8_CTIM
            stz   CR8_CTIM+1
            lda   #<CR8_CPARM
            ldx   #>CR8_CPARM
            jmp   SC_CREAT
