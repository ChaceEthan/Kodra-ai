const store={get(k,d){try{return JSON.parse(localStorage.getItem(k))||d}catch(e){return d}},set(k,v){try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}}};
let students=store.get('students',[{name:'Aline',cls:'P6',fee:'Paid'},{name:'Eric',cls:'S1',fee:'Pending'}]);
function render(){document.getElementById('rows').innerHTML=students.map((s,i)=>`<tr><td>${s.name}</td><td>${s.cls}</td><td>${s.fee}</td><td><button onclick="del(${i})">Delete</button></td></tr>`).join('');document.getElementById('statStudents').textContent='Students: '+students.length;document.getElementById('statFees').textContent='Fees paid: '+students.filter(s=>s.fee==='Paid').length;store.set('students',students);}
window.del=i=>{students.splice(i,1);render();};
document.getElementById('lf').onsubmit=e=>{e.preventDefault();const u={email:email.value,role:role.value};store.set('session',u);show(u);};
function show(u){login.hidden=true;dash.hidden=false;logout.hidden=false;user.textContent=u.email+' ('+u.role+')';render();}
logout.onclick=()=>{store.set('session',null);location.reload();};
document.getElementById('af').onsubmit=e=>{e.preventDefault();students.push({name:sname.value,cls:sclass.value,fee:'Pending'});e.target.reset();render();};
const ses=store.get('session',null);if(ses)show(ses);
