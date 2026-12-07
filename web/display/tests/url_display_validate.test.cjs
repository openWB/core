const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const modulePath = path.join(
	__dirname,
	"../../../packages/modules/display_themes/url_display/source/src/validateUrl.js",
);

async function validateTarget(input) {
	const module = await import(pathToFileURL(modulePath).href);
	return module.validateTarget(input);
}

test("allows IP addresses in local networks, with and without scheme and port", async () => {
	for (const input of [
		"192.168.1.20:7070",
		"http://192.168.1.20:7070/dashboard?x=1",
		"https://10.0.0.5",
		"http://172.16.0.1",
		"http://172.31.255.254",
		"http://127.0.0.1:8080",
		"http://169.254.10.10",
	]) {
		const result = await validateTarget(input);
		assert.ok(result.url, `${input}: ${result.error}`);
	}
});

test("rejects public and out-of-range IPv4 addresses", async () => {
	for (const input of ["http://8.8.8.8", "http://172.32.0.1", "http://192.169.0.1", "http://11.0.0.1", "http://100.64.0.1"]) {
		const result = await validateTarget(input);
		assert.equal(result.url, undefined, input);
		assert.match(result.error, /nicht im lokalen Netzwerk/);
	}
});

test("normalised IPv4 spellings are checked by their real address", async () => {
	assert.ok((await validateTarget("http://0x7f.1")).url);
	assert.ok((await validateTarget("http://2130706433")).url);
	assert.equal((await validateTarget("http://0x08080808")).url, undefined);
	assert.equal((await validateTarget("http://134744072")).url, undefined);
});

test("rejects host names", async () => {
	for (const input of ["evcc.local:7070", "http://localhost", "https://example.com"]) {
		const result = await validateTarget(input);
		assert.equal(result.url, undefined, input);
		assert.match(result.error, /Hostnamen werden nicht unterstützt/);
	}
});

test("checks IPv6 literals", async () => {
	for (const input of ["http://[::1]:8080", "http://[fd00::1]", "http://[fe80::1]", "http://[::ffff:192.168.1.5]"]) {
		const result = await validateTarget(input);
		assert.ok(result.url, `${input}: ${result.error}`);
	}
	for (const input of ["http://[2001:db8::1]", "http://[::ffff:8.8.8.8]", "http://[2a00:1450::1]"]) {
		const result = await validateTarget(input);
		assert.equal(result.url, undefined, input);
	}
});

test("rejects credentials, other protocols and empty values", async () => {
	assert.match((await validateTarget("http://user:pw@192.168.1.1")).error, /Zugangsdaten/);
	assert.match((await validateTarget("ftp://192.168.1.1")).error, /http:\/\/ und https:\/\//);
	assert.match((await validateTarget("")).error, /Keine URL/);
	assert.match((await validateTarget(undefined)).error, /Keine URL/);
	assert.match((await validateTarget("http://")).error, /Ungültige URL/);
});

test("error messages never contain path or query", async () => {
	const result = await validateTarget("http://8.8.8.8/secret/path?token=abc");
	assert.doesNotMatch(result.error, /secret|token/);
});
