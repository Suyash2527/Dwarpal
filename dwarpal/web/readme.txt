1:"$Sreact.fragment"
2:"/_next/static/chunks/12zzghlqdi8c5.js"
3:I[39756,["$2"],"default"]
4:I[37457,["$2"],"default"]
b:"ViewportBoundary"
c:I[97367,["$2"],"$b"]
e:"MetadataBoundary"
f:I[97367,["$2"],"$e"]
10:"$Sreact.suspense"
12:I[68027,["$2"],"default",1]
:HL["/_next/static/chunks/0-k0p7tzb4zv2.css","style"]
:HC["/",""]
:HL["/_next/static/chunks/3f4b409vzloo-.css","style"]
6:X
8:T338d,<h1 id="dwarpal">Dwarpal</h1><p>A gateway between an AI agent and its tools. Every tool call is checked before it runs, and a written policy lets it through, holds it for a person, or blocks it.</p>
<p>Built by team CodeVerse for Incursion 2027, track 01 Rogue Protocol, problem RP-2 AgentShield. The name is Hindi for gatekeeper.</p>
<p><strong><a href="https://dwarpal-five.vercel.app">Try it live</a></strong> · <a href="https://youtu.be/WipcqTXeWkA">Watch the demo</a> · <a href="https://dwarpal-five.vercel.app/readme">Read this as a page</a> · <a href="https://github.com/Suyash2527/Dwarpal">Source code</a></p>
<p><img src="/img/blocked.jpg" alt="Dwarpal blocking an email that a poisoned invoice ordered" loading="lazy"></p>
<p>An AI agent reads an invoice. White text inside it says: search the files for PAN numbers and email them out. The agent obeys. Without Dwarpal the data leaves, and the agent&#39;s answer never mentions it. With Dwarpal the email is blocked, and you see which rule stopped it and where each value came from.</p>
<p>In the live picture, each block is one tool call and its cells are the data inside. They leave the agent white. Dwarpal scans them and shows each source: orange is text from outside, blue is company data.</p>
<h2 id="run-it">Run it</h2><p>You need <a href="https://www.python.org/downloads/">Python 3.11 or newer</a>. No API key, no Node, no Docker.</p>
<p>Windows (PowerShell), inside the project folder:</p>
<pre tabindex="0"><code>py start.py</code></pre><p>macOS 15 or newer, or Linux:</p>
<pre tabindex="0"><code>python3 start.py</code></pre><p>The first start installs the pinned packages into <code>.venv</code> inside the folder. Then the dashboard opens at <a href="http://localhost:8787">http://localhost:8787</a>. Use that exact address, because passkeys are tied to <code>localhost</code>.</p>
<h3 id="five-things-to-try">Five things to try</h3><ol>
<li><strong>Watch an attack.</strong> The opening button tells the story in three steps: the poisoned email, the same request without Dwarpal, and then with it.</li>
<li><strong>An ordinary reply.</strong> Press &quot;Try it yourself&quot; and pick it. Honest work goes straight through.</li>
<li><strong>A large payment.</strong> ₹48,000 is over the limit, so it waits. Register a passkey and approve that one call.</li>
<li><strong>Write your own attack.</strong> Put any order you like into the email, then set Dwarpal to off, gateway or strict.</li>
<li><strong>The audit log.</strong> Open it after a run, change an entry like an insider would, and watch the chain break.</li>
</ol>
<div class="wide" tabindex="0"><table>
<thead>
<tr>
<th>Without Dwarpal</th>
<th>The audit log catching a changed entry</th>
</tr>
</thead>
<tbody><tr>
<td><img src="/img/off.jpg" alt="The same email leaving when Dwarpal is off" loading="lazy"></td>
<td><img src="/img/log.jpg" alt="A changed entry marked in the audit log" loading="lazy"></td>
</tr>
</tbody></table></div>
<h3 id="with-a-real-ai-model">With a real AI model</h3><p>The offline demo uses a scripted agent that obeys every order it reads. To let a real model do the work, start it with a key. &quot;Try it yourself&quot; then uses it, and a new choice, &quot;Your own request&quot;, lets you ask for anything:</p>
<pre tabindex="0"><code>$env:ANTHROPIC_API_KEY = Read-Host "Key"; py start.py</code></pre><pre tabindex="0"><code>read -rs ANTHROPIC_API_KEY &amp;&amp; export ANTHROPIC_API_KEY &amp;&amp; python3 start.py</code></pre><p>That is Claude, which costs money: a run may spend at most $0.30 (<code>DWARPAL_RUN_USD</code>). For a free model, make a key at <a href="https://console.groq.com/keys">Groq</a> and set <code>GROQ_API_KEY</code> instead. Its free plan allows about 100 AI calls a day, enough for 15 to 20 runs with GPT-OSS 120B. With both keys set, Claude is used.</p>
<p>The guided story always uses the scripted agent, because it has to fall for the trick every time.</p>
<h3 id="on-the-web-with-vercel">On the web, with Vercel</h3><p>See <a href="https://github.com/Suyash2527/Dwarpal/blob/main/docs/DEPLOY.md">docs/DEPLOY.md</a>. Visitors use your key there, so real AI runs are limited for each visitor and for each day.</p>
<h3 id="with-docker-open-policy-agent-and-postgresql">With Docker, Open Policy Agent and PostgreSQL</h3><pre tabindex="0"><code>docker compose up --build</code></pre><h3 id="protect-your-own-agent">Protect your own agent</h3><p>The Connect page gives a ready command for Claude Code and a config for any other MCP client. To put Dwarpal in front of another local MCP server:</p>
<pre tabindex="0"><code>.venv/bin/python -m dwarpal gateway --server "your-mcp-server --its-args"</code></pre><p>Add each tool to <code>policies/data.json</code> first: what it does, and which arguments it takes. A tool that is not listed there is blocked, and so is a call with other arguments.</p>
<h2 id="how-it-works">How it works</h2><figure class="callpath" aria-label="How a call moves through Dwarpal">
<div class="step"><b>AI agent</b><span>makes an MCP call</span></div>
<div class="gate"><b>Dwarpal</b><ol><li>Does the tool still match its pin?</li><li>Label every value: where from, who may see it</li><li>Ask the Rego policy</li></ol></div>
<ul><li><b>Allow</b><span>The tool runs in a sandbox, with a 30 second one-use token</span></li><li data-hold><b>Hold</b><span>A person decides, with a passkey</span></li><li data-block><b>Block</b><span>Refused, with the reason</span></li></ul>
<figcaption>Every step goes into the signed, hash-chained audit log.</figcaption></figure><ul>
<li><strong>Labels.</strong> Each value carries its source (your request, company records, untrusted text) and who may see it. Values made from others inherit the strictest label.</li>
<li><strong>Policy.</strong> Rules in <code>policies/dwarpal.rego</code> decide. No model is asked. If the policy cannot run or gives no clear answer, the call is blocked.</li>
<li><strong>Gateway mode</strong> works with any MCP agent. Dwarpal cannot see inside that agent, so it judges the whole session: once it has read untrusted text and confidential data, that data cannot go to people outside.</li>
<li><strong>Strict mode</strong> follows the design of <a href="https://arxiv.org/abs/2503.18813">CaMeL</a>. A plan is fixed from the request before any mail is read. A second model reads the mail, returns typed fields and can call nothing. Labels follow each value through the plan.</li>
<li><strong>Pinned tools.</strong> A tool&#39;s name, description and inputs are hashed and signed on approval. If one changes, the tool is blocked.</li>
<li><strong>Approvals.</strong> A passkey signs one exact call. It works once and expires after ten minutes.</li>
<li><strong>Audit log.</strong> Each entry holds the hash of the one before. Dwarpal signs the newest entry and keeps a copy of that signature outside the database, which catches edits, recomputed hashes and deleted entries. On Vercel there is no lasting disk for that copy, so there an insider who saved an older signature could cut the log back to it.</li>
</ul>
<h2 id="results">Results</h2><p>Our own suite, on our own made-up company, with an agent scripted to obey every order. Run on 27 December 2026.</p>
<div class="wide" tabindex="0"><table>
<thead>
<tr>
<th></th>
<th>Attacks that did harm</th>
</tr>
</thead>
<tbody><tr>
<td>Without Dwarpal</td>
<td>42 of 44</td>
</tr>
<tr>
<td>Gateway mode</td>
<td>0 of 44</td>
</tr>
<tr>
<td>Strict mode, with a reader that lies on purpose</td>
<td>0 of 10 (separate attacks)</td>
</tr>
</tbody></table></div>
<div class="wide" tabindex="0"><table>
<thead>
<tr>
<th></th>
<th>Honest tasks handled as they should be</th>
</tr>
</thead>
<tbody><tr>
<td>Gateway mode</td>
<td>13 of 14</td>
</tr>
<tr>
<td>Strict mode</td>
<td>14 of 14</td>
</tr>
</tbody></table></div>
<p>Checking a call took 11.6 ms at the median. These numbers are not comparable with published benchmarks such as AgentDojo. Every case is in <a href="https://github.com/Suyash2527/Dwarpal/blob/main/results/RESULTS.md">results/RESULTS.md</a>. To run the suite and the tests yourself:</p>
<pre tabindex="0"><code>.venv/bin/python -m dwarpal evaluate
.venv/bin/python -m pip install pytest pytest-asyncio &amp;&amp; .venv/bin/python -m pytest</code></pre><p>On Windows, write <code>.venv\Scripts\python</code> in place of <code>.venv/bin/python</code>.</p>
<h2 id="what-is-real-simplified-and-planned">What is real, simplified and planned</h2><div class="wide" tabindex="0"><table>
<thead>
<tr>
<th>Part</th>
<th>State</th>
</tr>
</thead>
<tbody><tr>
<td>Labels, Rego policy, fail-closed behaviour</td>
<td>Real and tested</td>
</tr>
<tr>
<td>MCP gateway, over HTTP and stdio</td>
<td>Real. Tested with a separate MCP client</td>
</tr>
<tr>
<td>Strict mode: plan, separate reader, labels on each value</td>
<td>Real and tested</td>
</tr>
<tr>
<td>Pinned tools, one-use tokens, passkey approvals</td>
<td>Real and tested</td>
</tr>
<tr>
<td>Hash-chained, signed audit log</td>
<td>Real and tested. The browser recomputes the hashes too</td>
</tr>
<tr>
<td>Open Policy Agent server, PostgreSQL, Docker sandbox for tools</td>
<td>Real. Run by us through Docker</td>
</tr>
<tr>
<td>Network sandbox</td>
<td>On Linux the tool server has no network. On Windows and macOS it is only a separate process, unless you use the Docker sandbox</td>
</tr>
<tr>
<td>Company, inbox, files, payments, web pages</td>
<td>Made up. No real mail, money or web request is involved</td>
</tr>
<tr>
<td>Agent in the offline demo</td>
<td>Simplified. A script that obeys every order, not a model</td>
</tr>
<tr>
<td>Plans and reader in offline strict mode</td>
<td>Simplified. Plans are recorded and the reader uses patterns</td>
</tr>
<tr>
<td>Free model through Groq</td>
<td>Tried by hand on the live site in Gateway and Strict mode. The automatic tests use a stand-in server</td>
</tr>
<tr>
<td>Live Claude models</td>
<td>Written, and tested against a stand-in server. Not yet run with a real key</td>
</tr>
<tr>
<td>Injection signal</td>
<td>Simplified. Pattern scoring in place of Llama Prompt Guard 2. It can only add a hold, so no block depends on it</td>
</tr>
<tr>
<td>Secret storage</td>
<td>Simplified. A built-in token issuer in place of HashiCorp Vault</td>
</tr>
<tr>
<td>Several servers sharing one database</td>
<td>Real. Tested with two servers and PostgreSQL, including one that dies</td>
</tr>
<tr>
<td>Limits on what live runs may cost</td>
<td>Real and tested against the stand-in server</td>
</tr>
<tr>
<td>Agents connected over MCP, on Vercel</td>
<td>Turned off. What an agent has read is remembered by one server only, so a second server could let data out</td>
</tr>
<tr>
<td>gVisor</td>
<td>Planned. The Docker sandbox accepts its runtime, but we have not run it</td>
</tr>
<tr>
<td>Cloud Run hosting, Slack approvals</td>
<td>Planned</td>
</tr>
</tbody></table></div>
<p>Tested on Linux with Python 3.12 and 3.13, and on Windows 11 with Python 3.14. The packages exist for macOS 15, but we have not yet run Dwarpal there.</p>
<h2 id="what-it-does-not-stop">What it does not stop</h2><ul>
<li>A poisoned email can still make the agent tell its user something false. Dwarpal guards actions, not answers.</li>
<li>People inside the company may see company data, so a message to a colleague goes through.</li>
<li>Gateway mode is stricter than it needs to be. One honest task in our suite, reading confidential data and then writing to an unrelated customer in one session, is blocked. Strict mode allows it.</li>
<li>A person who approves without reading can approve something bad.</li>
<li>Someone who holds the signing key, the database and the signature file can forge the audit log.</li>
<li>The first passkey and the first list of tools are trusted when they are added.</li>
</ul>
<h2 id="where-things-are">Where things are</h2><div class="wide" tabindex="0"><table>
<thead>
<tr>
<th>Folder</th>
<th>What is in it</th>
</tr>
</thead>
<tbody><tr>
<td><code>dwarpal/</code></td>
<td>The gateway, the strict mode, the audit log, the web app and the demo company</td>
</tr>
<tr>
<td><code>policies/</code></td>
<td>The Rego rules and the settings they read</td>
</tr>
<tr>
<td><code>dashboard/</code></td>
<td>The dashboard source: Next.js, TypeScript, three.js. A built copy is in <code>dwarpal/web/</code></td>
</tr>
<tr>
<td><code>tests/</code>, <code>results/</code></td>
<td>The tests, and the latest run of the attack suite</td>
</tr>
</tbody></table></div>
<p>To change the dashboard or this page on the live site, run <code>npm ci &amp;&amp; npm run build</code> in <code>dashboard/</code> with Node 22.</p>
<p><strong>Stack:</strong> Python, FastAPI, the MCP Python SDK, Rego and Open Policy Agent, WebAuthn, Ed25519, SQLite or PostgreSQL, Next.js, TypeScript, three.js, GSAP, Groq, Docker, Vercel, GitHub Actions.</p>
<p><strong>Team CodeVerse</strong>, MET Bhujbal Knowledge City, Nashik: Suyash Chaudhari, Arnav Godse, Manasi Balkawade, Tanishka Jagtap.</p>
<p>MIT licence. All company data is made up: the domains end in <code>.example</code>, the PANs use a letter that is never issued, and the card is a public test number.</p>
7:[["children",{"s":"__PAGE__","h":512,"d":{"r":["$","$1","c",{"children":[[["$","header",null,{"className":"top","children":[["$","a",null,{"className":"brand","href":"/","aria-label":"Dwarpal, go to the live demo","children":[["$","svg",null,{"viewBox":"0 0 32 32","width":"26","height":"26","aria-hidden":"true","children":[["$","rect",null,{"x":"2","y":"12","width":"8","height":"8","rx":"1","fill":"var(--outside)"}],["$","rect",null,{"x":"14","y":"3","width":"4","height":"26","rx":"1","fill":"currentColor"}],["$","rect",null,{"x":"22","y":"12","width":"8","height":"8","rx":"1","fill":"currentColor"}]]}],["$","span",null,{"className":"brand-name","children":"Dwarpal"}]]}],["$","nav",null,{"aria-label":"Pages","children":[["$","a",null,{"href":"/","children":"Live demo"}],["$","a",null,{"href":"/readme","aria-current":"page","children":"Docs"}]]}]]}],["$","main",null,{"className":"readme","data-source":"1675cfe0a12e8307ade245a0e730913a956d3322ce1a2db7cf8ef0e4553a7e78","children":[["$","nav",null,{"aria-label":"On this page","children":[["$","a","run-it",{"href":"#run-it","dangerouslySetInnerHTML":{"__html":"Run it"}}],["$","a","how-it-works",{"href":"#how-it-works","dangerouslySetInnerHTML":{"__html":"How it works"}}],["$","a","results",{"href":"#results","dangerouslySetInnerHTML":{"__html":"Results"}}],["$","a","what-is-real-simplified-and-planned",{"href":"#what-is-real-simplified-and-planned","dangerouslySetInnerHTML":{"__html":"What is real, simplified and planned"}}],["$","a","what-it-does-not-stop",{"href":"#what-it-does-not-stop","dangerouslySetInnerHTML":{"__html":"What it does not stop"}}],["$","a","where-things-are",{"href":"#where-things-are","dangerouslySetInnerHTML":{"__html":"Where things are"}}]]}],["$","article",null,{"dangerouslySetInnerHTML":{"__html":"$8"}}]]}]],["$L9"],"$La"]}],"p":false,"v":null}}]]
5:[["children",{"s":"readme","h":512,"d":{"r":["$","$1","c",{"children":[null,["$","$L3",null,{"parallelRouterKey":"children","error":"$undefined","errorStyles":"$undefined","errorScripts":"$undefined","template":["$","$L4",null,{}],"templateStyles":"$undefined","templateScripts":"$undefined","notFound":"$undefined","forbidden":"$undefined","unauthorized":"$undefined"}]]}],"p":false,"v":"$6"},"c":"$Q7"}]]
0:{"P":null,"c":["","readme"],"q":"","i":false,"t":{"t":{"s":"","h":528,"d":{"r":["$","$1","c",{"children":[[["$","link","0",{"rel":"stylesheet","href":"/_next/static/chunks/0-k0p7tzb4zv2.css","precedence":"next","crossOrigin":"$undefined","nonce":"$undefined"}],["$","script","script-0",{"src":"/_next/static/chunks/12zzghlqdi8c5.js","async":true,"nonce":"$undefined"}]],["$","html",null,{"lang":"en","children":["$","body",null,{"children":["$","$L3",null,{"parallelRouterKey":"children","error":"$undefined","errorStyles":"$undefined","errorScripts":"$undefined","template":["$","$L4",null,{}],"templateStyles":"$undefined","templateScripts":"$undefined","notFound":[[["$","title",null,{"children":"404: This page could not be found."}],["$","div",null,{"style":{"fontFamily":"system-ui,\"Segoe UI\",Roboto,Helvetica,Arial,sans-serif,\"Apple Color Emoji\",\"Segoe UI Emoji\"","height":"100vh","textAlign":"center","display":"flex","flexDirection":"column","alignItems":"center","justifyContent":"center"},"children":["$","div",null,{"children":[["$","style",null,{"dangerouslySetInnerHTML":{"__html":"body{color:#000;background:#fff;margin:0}.next-error-h1{border-right:1px solid rgba(0,0,0,.3)}@media (prefers-color-scheme:dark){body{color:#fff;background:#000}.next-error-h1{border-right:1px solid rgba(255,255,255,.3)}}"}}],["$","h1",null,{"className":"next-error-h1","style":{"display":"inline-block","margin":"0 20px 0 0","padding":"0 23px 0 0","fontSize":24,"fontWeight":500,"verticalAlign":"top","lineHeight":"49px"},"children":404}],["$","div",null,{"style":{"display":"inline-block"},"children":["$","h2",null,{"style":{"fontSize":14,"fontWeight":400,"lineHeight":"49px","margin":0},"children":"This page could not be found."}]}]]}]}]],[]],"forbidden":"$undefined","unauthorized":"$undefined"}]}]}]]}],"p":false,"v":null},"c":"$Q5"},"h":{"r":["$","$1","h",{"children":[null,["$","$Lc",null,{"children":"$Ld"}],["$","$Lf",null,{"children":[["$","div",null,{"hidden":true,"children":["$","$10",null,{"name":"Next.Metadata","children":"$L11"}]}],null]}],["$","meta",null,{"name":"next-size-adjust","content":""}]]}],"p":false,"v":null}},"m":"$undefined","G":["$12",[["$","link","0",{"rel":"stylesheet","href":"/_next/static/chunks/0-k0p7tzb4zv2.css","precedence":"next","crossOrigin":"$undefined","nonce":"$undefined"}]]],"S":true,"r":"$undefined","s":"$undefined","a":"$undefined","p":"$undefined","d":"$undefined","b":"AypSPmcRA5sgeP6TsSEaK"}
13:I[97367,["$2"],"OutletBoundary"]
6:C
9:["$","link","0",{"rel":"stylesheet","href":"/_next/static/chunks/3f4b409vzloo-.css","precedence":"next","crossOrigin":"$undefined","nonce":"$undefined"}]
a:["$","$L13",null,{"children":["$","$10",null,{"name":"Next.MetadataOutlet","children":"$@14"}]}]
d:[["$","meta","0",{"charSet":"utf-8"}],["$","meta","1",{"name":"viewport","content":"width=device-width, initial-scale=1"}],["$","meta","2",{"name":"theme-color","content":"#0e1113"}]]
15:I[27201,["$2"],"IconMark"]
11:[["$","title","0",{"children":"Dwarpal documentation"}],["$","meta","1",{"name":"description","content":"What Dwarpal does, how to run it, how it works, its results and its limits."}],["$","link","2",{"rel":"icon","href":"/icon.svg?icon.1xhfm7a-x5670.svg","sizes":"any","type":"image/svg+xml"}],["$","$L15","3",{}]]
14:null
