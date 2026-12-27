# Who may talk to the app's local server?

Type: grilling
Label: wayfinder:grilling
Status: open

## Question

The page talks to Python through a server on 127.0.0.1. Today the server checks the Host header, and requests that change something also need an `X-Select-Tool` header. That stops other websites, but any program on the same Mac can still read clip names and previews, save answers and create a timeline. Is that acceptable for a public app, or should the app pass Python a secret at launch that every request must carry?
