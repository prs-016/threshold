// Test-only ed25519 keys from Node's crypto, to stand in for a wallet's keypair.
import { createPrivateKey, createPublicKey, sign } from "node:crypto";

/** An ed25519 key from a 32-byte seed (every byte = seedByte), PKCS#8-wrapped for Node. */
export function ed25519FromSeed(seedByte) {
  const seed = Buffer.alloc(32, seedByte);
  const privateKey = createPrivateKey({
    key: Buffer.concat([Buffer.from("302e020100300506032b657004220420", "hex"), seed]),
    format: "der",
    type: "pkcs8",
  });
  const spki = createPublicKey(privateKey).export({ format: "der", type: "spki" });
  const publicKey = new Uint8Array(spki.subarray(spki.length - 32));
  return {
    publicKey,
    sign: (bytes) => new Uint8Array(sign(null, Buffer.from(bytes), privateKey)),
  };
}
