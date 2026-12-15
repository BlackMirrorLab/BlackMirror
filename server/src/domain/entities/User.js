export class User {
    constructor(id, name, email, passwordHash = null, legacyPassword = null) {
        this.id = id;
        this.name = name;
        this.email = email;
        this.passwordHash = passwordHash;
        this.legacyPassword = legacyPassword;
    }
}
