# Swag Labs - Login, Cart and Checkout

User story: As a shopper I want to log in, add products to my cart and check out so that I can buy items.

Acceptance criteria:
- AC1: A registered user can log in with a valid username and password and lands on the Products page.
- AC2: A locked-out user sees the error "Sorry, this user has been locked out." and stays on the login page.
- AC3: Username and password are both required; submitting either empty shows a specific error message.
- AC4: The Products page lists 6 products, each with a name, price and "Add to cart" button.
- AC5: Products can be sorted by Name (A to Z / Z to A) and by Price (low to high / high to low).
- AC6: Adding a product updates the cart badge count; removing it decrements the count.
- AC7: Checkout requires First Name, Last Name and Postal Code; missing fields show an error.
- AC8: The overview page shows item total, tax and total, where total = item total + tax.
- AC9: Finishing checkout shows "Thank you for your order!" and empties the cart.
- AC10: The user can log out from the menu and is returned to the login page.
