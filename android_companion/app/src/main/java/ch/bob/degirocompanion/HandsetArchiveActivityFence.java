package ch.bob.degirocompanion;

import java.util.concurrent.atomic.AtomicReference;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Process-local cancellation fence for archive work. Foreground starts and
 * list mutations invalidate before doing their original work. No foreground
 * operation acquires an archive lock or waits for a background job here.
 * A cancelled token never becomes valid again, even after foreground ends.
 * The fence is an activity/latency guard, NOT retention or restore authority.
 */
final class HandsetArchiveActivityFence {
    static final long MAX_PERMIT_MILLIS=120_000L;
    private static final AtomicReference<Token> CURRENT=new AtomicReference<>(new Token());
    static final class Token {
        private Token(){}
        boolean current(){return CURRENT.get()==this;}
    }
    static Token observe(){return CURRENT.get();}
    static void invalidate(){CURRENT.set(new Token());}
    /** Establish an exclusive local archive attempt without erasing a
     * foreground invalidation observed since the preceding main-thread check. */
    static Token beginIfCurrent(Token observed){
        if(observed==null)return null;
        Token next=new Token();
        return CURRENT.compareAndSet(observed,next)?next:null;
    }
    static final class Permit {
        private final Token token;
        private final long issued;
        private final AtomicBoolean cancelled=new AtomicBoolean(false);
        private Permit(Token token,long issued){this.token=token;this.issued=issued;}
        boolean valid(long elapsed){
            if(!token.current()||elapsed<issued||elapsed-issued>=MAX_PERMIT_MILLIS)cancel();
            return !cancelled.get()&&token.current();
        }
        void cancel(){cancelled.set(true);}
    }
    /** The actual Android adapter must perform its idle checks on main first. */
    static Permit permit(Token observed,long elapsed){
        return observed!=null&&elapsed>=0&&observed.current()?new Permit(observed,elapsed):null;
    }
    private HandsetArchiveActivityFence(){}
}
