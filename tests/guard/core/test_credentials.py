import json
import time

import pytest

from omit_guard.credentials import is_secret_field
from omit_guard.patterns import PatternDetector
from omit_guard.types import BATCH_SEP

ONLY = frozenset({"SECRET"})


def redacted(text):
    for d in reversed(PatternDetector().detect(text, ONLY)):
        text = text[:d.start] + "<S>" + text[d.end:]
    return text


HIDE = [
    ("BACKEND_TOKEN=abc123def456", "abc123def456"),
    ("RESEND_TOKEN=abc123def456", "abc123def456"),
    ("DEVELOPER_TOKEN=abc123def456", "abc123def456"),
    ('{"homepage_token":"abc123def456"}', "abc123def456"),
    ("DB_PASSWORD=hunter2hunter2", "hunter2hunter2"),
    ("PASSWORD=password", "=password"),
    ("export PGPASSWORD=changeme", "changeme"),
    ("DB_PASS=letmein", "letmein"),
    ("MYSQL_PWD=/abc123", "/abc123"),
    ("SMTP_PASSWORD=ab'c\"d1;e", "d1;e"),
    ("DB_PASSWORD_PROD=winter", "winter"),
    ("JWT_SECRET=abcdefabcdef", "abcdefabcdef"),
    ("STRIPE_API_KEY=abc123def456", "abc123def456"),
    (".env:12:DB_PASSWORD=hunter2", "hunter2"),
    ("password: hunter2hunter2", "hunter2hunter2"),
    ("  password: changeme\n", "changeme"),
    ("password = Tr0ub4dor!9", "Tr0ub4dor!9"),
    ("spring.datasource.password=Kestrel$55", "Kestrel$55"),
    ("Password: Winter#2025.", "Winter#2025"),
    ("Your password is Winter#2025", "Winter#2025"),
    ("Passwort: Sommer2025", "Sommer2025"),
    ("contraseña: Verano2025", "Verano2025"),
    ("API key: abc123def456", "abc123def456"),
    ('{"password": "p4ssW0rd!!"}', "p4ssW0rd!!"),
    ('{"dbPassword":"a\\"b9c"}', "b9c"),
    ('log: {\\"password\\":\\"hunter2\\",\\"a\\":1}', "hunter2"),
    ('{"password": 12345678}', "12345678"),
    ('password: "correct horse battery staple"', "horse"),
    ("password = 'hunter'", "hunter"),
    ('password: str = "hunter"', "hunter"),
    ('if password == "hunter":', "hunter"),
    ('password = "truncated by a line lim', "truncated"),
    ('"passwordHash": "$2b$12$abcdefghijk"', "$2b$12$abcdefghijk"),
    ("postgres://admin:S3cretPw@db.example.com/prod", "S3cretPw"),
    ("redis://:S3cr@tPw@cache:6379/0", "S3cr"),
    ("mysql --password hunter2 -u root", "hunter2"),
    ("tool --api-key=abc123def456", "abc123def456"),
    ("Authorization: Bearer abcdef0123456789abcdef", "abcdef0123456789abcdef"),
    ("Authorization: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA=="),
    ("machine h login bob password hunter2", "hunter2"),
    ("<password>hunter</password>", ">hunter<"),
    ("Server=x;User Id=sa;Password=abc12;", "abc12"),
    ('<add key="DbPassword" value="hunter" />', "hunter"),
    ("password: aHVudGVyMg==\n", "aHVudGVyMg"),
    ("password: hunter2=x9y", "hunter2"),
    ("password: Pa55word=abcdef12", "Pa55word"),
    ('password: str="hunter"', "hunter"),
    ("x --password 'hun ter2'", "ter2"),
    ('- "POSTGRES_PASSWORD=exa mple"', "mple"),
    ("password: 'it''s99x'", "s99x"),
    ('{\\"password\\":\\"hu\\\\\\"nt99\\"}', "nt99"),
    ("postgres://admin:p@ss/w0rd@h/db", "w0rd"),
    ('~ password = "old9xx" -> "new9xx"', "new9xx"),
    ("password: !vault hunter2x", "hunter2x"),
    ("POSTGRES_PASSWORD: Example", "Example"),
    ("password: admin", "admin"),
    ("password: letmein # dev", "letmein"),
    ("password=letmein", "letmein"),
    ("host=h user=u password=hunter dbname=x", "hunter"),
    ("os.environ['DB_PASSWORD'] = 'hunter2x'", "hunter2x"),
    ("define('DB_PASSWORD', 'hunter2x');", "hunter2x"),
    ("<DbPassword>hunter</DbPassword>", ">hunter<"),
    ("SECRET_KEY_BASE=abcdef0123456789abcdef", "abcdef0123456789abcdef"),
    ("PASS=hunter2x", "hunter2x"),
    ("ADMIN_PW=hunter2x", "hunter2x"),
    ("API_KEY=abcdefghijkl", "abcdefghijkl"),
    ("password: |\n  hunter2x\n  line2y\nuser: bob", "line2y"),
    ('{"password":\n  "hunter2x"}', "hunter2x"),
    ("**Password:** hunter2x", "hunter2x"),
    ("curl -s -u bob:hunter2x https://h", "hunter2x"),
    ("ALTER USER bob WITH PASSWORD 'hunter2x';", "hunter2x"),
    ('{"password":"{x9y"}', "{x9y"),
    ('{"password":"[abc9"}', "[abc9"),
    ('{"password":"%w0rd99"}', "%w0rd99"),
    ("refresh_token: abc123def456", "abc123def456"),
    ("- name: DB_PASSWORD\n  value: hunter\n", "hunter"),
    ('{"name": "DB_PASSWORD", "value": "hunter"}', "hunter"),
]


@pytest.mark.parametrize("text,value", HIDE)
def test_credential_is_hidden(text, value):
    assert value in text
    assert value not in redacted(text)


KEEP = [
    '{"maxToken":"abc123def456"}',
    '{"nextPageToken":"abc123def456"}',
    '{"nextpagetoken":"abc123def456"}',
    "INPUT_TOKEN=abc123def456",
    'password = os.environ["DB_PASSWORD"]',
    "password = getpass.getpass()",
    "password = settings.db_password",
    "token = get_token2(x)",
    "token = args[0]",
    "password: string;",
    "password: str",
    "password: Optional[str] = None",
    "password: null",
    "password = None",
    "def login(user, password):",
    "f(password=password)",
    "password: userPassword,",
    "DB_PASSWORD=${DB_PASSWORD}",
    "DB_PASSWORD=$DB_PASSWORD",
    "DB_PASSWORD=",
    'password: ""',
    'password: "{{ vault_password }}"',
    'DB_PASSWORD="<your-password>"',
    "password: ********",
    '"password": {"type": "string"}',
    '"password": "Password"',
    "max_tokens: 4096",
    "password: Option<String>,",
    "secret_key: Vec<u8>,",
    "password: user?.password,",
    "password: !isValid,",
    "WHERE password = :password",
    "PASSWORD=$1",
    "DB_PASSWORD=$(cat /run/secrets/db)",
    "password: {{ vault_password }}",
    'const token = req.headers.authorization?.split(" ")[1];',
    '"cost_per_token": 0.0000015',
    "total_token: 1234567",
    "password: SecretStr",
    '"SECRET": {\n  "type": "string"\n}',
    "PASSWORDS_SECRET: [",
    'sh -c "TOKEN=\\$(cat /root/.token); x"',
    '{"password":null,"user":"bob","host":"db1"}',
    '{"must_change_password":0,"count":0}',
    '{"token":true,"password":false,"x":[{"password":null}]}',
    '{"nextToken":"abc123def456","sync_token":"abc123def456","resumeToken":"abc123def456"}',
    "max_token: 128000",
    'verify_pass="accuracy"',
    "HighPass::new().process(&mut x)",
    'login({"passphrase": PASSPHRASE})',
    "access_key: WEB3_ACCESS_KEY,",
    "'PWD': '/'",
    "with `password:`, or `API_KEY=...`",
    "a file with no password is refused",
    "a document whose last token is PERSON-14",
    '{"progressToken": "a1b2c3d4", "nextPageToken": "a1b2c3d4", "continuation_token": "a1b2c3d4"}',
    "secretary: Jane12345",
    "PWD=/home/bob/app1",
    "OLDPWD=C:/work/app1",
    "tokenizer: cl100k_base",
    "Unexpected token: identifier",
    "# pass 45",
    "bypass=enabled1",
    "https://example.com:8080/a?b=c@d",
    '<input type="password" name="password">',
    "Reset your password in the settings page",
    "Password: at least 12 characters",
]


@pytest.mark.parametrize("text", KEEP)
def test_code_and_prose_stay_readable(text):
    assert redacted(text) == text


def test_a_match_never_crosses_a_batched_string():
    assert redacted("password:" + BATCH_SEP + "hunter2") == "password:" + BATCH_SEP + "hunter2"


@pytest.mark.parametrize("key,value,expected", [
    ("password", "hunter2", True), ("DB_PASSWORD", "changeme", True), ("apiKey", "abc123def456", True),
    ("password", "string", False), ("password", "", False), ("password", "${X}", False),
    ("max_tokens", "4096", False), ("token", "identifier", False), ("description", "hunter2", False),
    ("password", "true", False), ("PWD", "/home/bob", False),
])
def test_field(key, value, expected):
    assert is_secret_field(key, value) is expected


@pytest.mark.parametrize("unit", ["password", "password=", "://a:", "password: ", "name: x_password ", 'password="', "a.b_",
                                  "password={", "password=a.b(", "password='", "--password "])
def test_long_input_is_linear(unit):
    text = unit * (200_000 // len(unit))
    t = time.perf_counter()
    PatternDetector().detect(text, ONLY)
    assert time.perf_counter() - t < 3


def test_a_number_in_minified_json_hides_only_itself():
    assert redacted('{"token":5123456,"model":"x"}') == '{"token":<S>,"model":"x"}'


@pytest.mark.parametrize("head", ["name: password", 'name="password"', "password", "password:", "--password", "login a", "Bearer", '"password": "'])
@pytest.mark.parametrize("pad", [" ", "\\", "\t", "=", ":", "a", "a ", "<"])
def test_long_padding_is_linear(head, pad):
    t = time.perf_counter()
    PatternDetector().detect(head + pad * 200_000, ONLY)
    assert time.perf_counter() - t < 2


def test_only_the_value_goes():
    assert redacted("password: |\n  a1b2\nuser: bob") == "password: |\n  <S>\nuser: bob"
    assert redacted('-e "DB_PASSWORD=a b" img') == '-e "DB_PASSWORD=<S>" img'
    assert redacted("host=h password=hunter dbname=x") == "host=h password=<S> dbname=x"


def test_json_dump_of_a_record():
    record = {"customer": "x", "username": "colmh_ops", "password": "p4ssW0rd!!"}
    assert "p4ssW0rd!!" not in redacted(json.dumps(record))
    assert "p4ssW0rd!!" not in redacted(json.dumps(record, indent=2))
