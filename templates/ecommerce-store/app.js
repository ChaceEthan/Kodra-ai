const products=[{id:1,name:'Phone X',price:299},{id:2,name:'Laptop Pro',price:899},{id:3,name:'Headphones',price:79},{id:4,name:'Smartwatch',price:149}];let cart=[];
function render(list=products){grid.innerHTML=list.map(p=>`<article><h3>${p.name}</h3><p>$${p.price}</p><button onclick="add(${p.id})">Add to Cart</button></article>`).join('');}
window.add=id=>{cart.push(products.find(p=>p.id===id));cartBtn.textContent='Cart ('+cart.length+')';drawer.hidden=false;items.innerHTML=cart.map(p=>`<p>${p.name} $${p.price}</p>`).join('');total.textContent='Total: $'+cart.reduce((a,p)=>a+p.price,0);};
q.oninput=()=>render(products.filter(p=>p.name.toLowerCase().includes(q.value.toLowerCase())));
checkout.onclick=()=>{msg.textContent=cart.length?'Order placed! Thank you.':'Cart is empty.';cart=[];cartBtn.textContent='Cart (0)';};
render();
