// Works with the keys that sign updates.
//
//   swift mac/update-key.swift make-test FOLDER              makes a key for trials: TEST-update-key and TEST-update-key.pub
//   swift mac/update-key.swift check PUBLIC SIGNATURE FILE   fails unless the signature of the file belongs to the public key
//
// Sparkle's own generate_keys makes the real key. It puts every key in the Keychain, where a key for trials does not belong.
import CryptoKit
import Foundation

func fail(_ text: String) -> Never {
    FileHandle.standardError.write(Data((text + "\n").utf8))
    exit(1)
}

let arguments = Array(CommandLine.arguments.dropFirst())
switch arguments.first {
case "make-test" where arguments.count == 2:
    let file = URL(fileURLWithPath: arguments[1]).appendingPathComponent("TEST-update-key")
    let key = Curve25519.Signing.PrivateKey()
    // The format of Sparkle's tools: 32 bytes as base64.
    let made = FileManager.default.createFile(atPath: file.path, contents: Data(key.rawRepresentation.base64EncodedString().utf8),
                                              attributes: [.posixPermissions: 0o600])
    guard made else { fail("\(file.path) could not be written.") }
    try Data((key.publicKey.rawRepresentation.base64EncodedString() + "\n").utf8).write(to: file.appendingPathExtension("pub"))
case "check" where arguments.count == 4:
    guard let bytes = Data(base64Encoded: arguments[1]), let key = try? Curve25519.Signing.PublicKey(rawRepresentation: bytes) else {
        fail("The public key is not valid.")
    }
    guard let signature = Data(base64Encoded: arguments[2]),
          key.isValidSignature(signature, for: try Data(contentsOf: URL(fileURLWithPath: arguments[3]))) else {
        fail("The signature does not belong to the public key.")
    }
default:
    fail("The first lines of update-key.swift say how to use it.")
}
