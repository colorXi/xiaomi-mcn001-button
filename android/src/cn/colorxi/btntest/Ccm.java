package cn.colorxi.btntest;

import java.util.Arrays;

import javax.crypto.Cipher;
import javax.crypto.spec.SecretKeySpec;

/**
 * 最小 AES-CCM 解密（仅用于 MiBeacon v5：nonce 12 字节、L=3、tag 4 字节、AAD 1 字节）。
 * 不依赖 Android 的 "AES/CCM" provider（不同 ROM 行为不一致），用 AES/ECB 手工拼。
 */
final class Ccm {

    private Ccm() {}

    static byte[] decrypt(byte[] key, byte[] nonce, byte[] aad, byte[] ct, byte[] mic) throws Exception {
        int L = 15 - nonce.length;                 // 3
        int n = ct.length;

        // B0 = flags | nonce | Q(len(ct) in L bytes)
        byte[] b0 = new byte[16];
        int flags = (aad.length > 0 ? 0x40 : 0) | (((mic.length - 2) / 2) << 3) | (L - 1);
        b0[0] = (byte) flags;
        System.arraycopy(nonce, 0, b0, 1, nonce.length);
        for (int k = 0; k < L; k++) {
            b0[15 - k] = (byte) ((n >>> (8 * k)) & 0xff);
        }

        // CBC-MAC: X1 = E(B0)
        byte[] x = ecb(key, b0);

        // AAD：2 字节长度 + aad + 零填充到 16
        if (aad.length > 0) {
            byte[] blk = new byte[16];
            blk[0] = (byte) ((aad.length >>> 8) & 0xff);
            blk[1] = (byte) (aad.length & 0xff);
            System.arraycopy(aad, 0, blk, 2, aad.length);
            x = ecb(key, xor16(x, blk));
        }

        // CTR 解密：S_i = E(A_i)，A_i = (L-1) | nonce | i (L 字节大端)
        byte[] s0 = ctrBlock(key, nonce, 0, L);
        byte[] pt = new byte[n];
        for (int off = 0; off < n; off += 16) {
            byte[] s = ctrBlock(key, nonce, off / 16 + 1, L);
            int len = Math.min(16, n - off);
            for (int j = 0; j < len; j++) {
                pt[off + j] = (byte) (ct[off + j] ^ s[j]);
            }
        }

        // 对明文继续 CBC-MAC
        for (int off = 0; off < n; off += 16) {
            byte[] blk = new byte[16];
            int len = Math.min(16, n - off);
            System.arraycopy(pt, off, blk, 0, len);
            x = ecb(key, xor16(x, blk));
        }

        // tag = X xor S0 的前 mic.length 字节
        byte[] tag = new byte[mic.length];
        for (int k = 0; k < mic.length; k++) {
            tag[k] = (byte) (x[k] ^ s0[k]);
        }
        if (!Arrays.equals(tag, mic)) {
            throw new SecurityException("ccm tag mismatch");
        }
        return pt;
    }

    private static byte[] ecb(byte[] key, byte[] block) throws Exception {
        Cipher c = Cipher.getInstance("AES/ECB/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(key, "AES"));
        return c.doFinal(block);
    }

    private static byte[] ctrBlock(byte[] key, byte[] nonce, int counter, int L) throws Exception {
        byte[] a = new byte[16];
        a[0] = (byte) (L - 1);
        System.arraycopy(nonce, 0, a, 1, nonce.length);
        for (int k = 0; k < L; k++) {
            a[15 - k] = (byte) ((counter >>> (8 * k)) & 0xff);
        }
        return ecb(key, a);
    }

    private static byte[] xor16(byte[] a, byte[] b) {
        byte[] o = new byte[16];
        for (int i = 0; i < 16; i++) o[i] = (byte) (a[i] ^ b[i]);
        return o;
    }
}
