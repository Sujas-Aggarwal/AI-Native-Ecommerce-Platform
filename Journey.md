ok so first things first, we need to get a dataset.
I want a clean dataset of glasses which i can use to build rag pipelines, recommendation system
and other necessary stuff, after all how can a glasses company go without glasses.

update:
i got this dataset - https://www.kaggle.com/api/v1/datasets/download/egorovlvan/glasses-dataset

issue:
the glasses are clean, the images are crisp but the dataset is unlabeled.

time is a constraint so it wouldnt be wise ki abhi baith ke categorise karu, lets do this -
1. remove all the human faces since i dont know which glasses is review of what.
2. lets zero shot all the glasses and get atleast some labels, or we can try with unsupervised clustering too,
i think i will get something interesting using that.
3. lets maintain a clean dataset by giving it a proper sku to each glass and then assign some price also, to ensure we have somewhat real database.


update:
letss gooo, it worked really good, we just used the grey area percentage to remove the unwanted human faces.
we can now have proper glasses only

update:
actually i want to keep some human images still since it may be helpful for reviews showing in the app which will look good.

without the tags, for now i am just saving the db with sku, linked images, variants, photo with human.

I was hoping that the images will contain some meta information which can be useful for me but there is nothing like that unfortunately -
ExifTool Version Number         : 13.68
File Name                       : pm0571_2.jpg
Directory                       : ./data/glasses/eyeglasses/1/product
File Size                       : 83 kB
File Modification Date/Time     : 2023:05:27 21:06:08+05:30
File Access Date/Time           : 2026:12:16 22:14:40+05:30
File Inode Change Date/Time     : 2026:12:16 22:13:46+05:30
File Permissions                : -rw-rw-r--
File Type                       : JPEG
File Type Extension             : jpg
MIME Type                       : image/jpeg
JFIF Version                    : 1.01
Resolution Unit                 : None
X Resolution                    : 1
Y Resolution                    : 1
Image Width                     : 2400
Image Height                    : 1200
Encoding Process                : Baseline DCT, Huffman coding
Bits Per Sample                 : 8
Color Components                : 3
Y Cb Cr Sub Sampling            : YCbCr4:2:0 (2 2)
Image Size                      : 2400x1200
Megapixels                      : 2.9

this is all the exif information it has.

we got 2871 different skus and about 13935 cool images of them.
this is really good isnt it?

there is one thing that needs to be noted that we have 1843 parent products, like 2871 are when we include the 
color and texture variants, i am calling it PKUs.

update:
i am trying this model "google/siglip2-base-patch16-224" to zero-shot the labels.
my own machine is m2 pro, so it wasn't a hassle to run it locally. (saved money yyayy)
I am categorising on these grounds - 
frame_shape
frame_thickness
frame_color
color_pattern
frame_finish
frame_transparency
frame_texture
frame_construction
bridge_type
nose_pad_type
frame_material

it worked good, out of 72 random samples i visually checked, we got these numbers -
Thickness and construction were assigned for about 94% of products, color for 84%, pattern for 71%, and shape for 69%.

for automated testing of stuff, i am using ai by merging multiple images in 1 and getting them reviewed at once to save tokens.

update:
i added a cluster algo also, to ensure we can use that for better recommendations.

update:
that was good but didnt help much as the skus belonging to same pku got clustered but we were already aware of that since our data model already supported the pku and sku relationship.
whatever, didnt wasted much time anyway so its fine i guess.


note:
now we are at the hardest part of our stuff now.
we have the data so the excuse of not having enough data is now over.

what i have in mind that we need to do ->
1. let's make an ai first which can actually help with the purchase to the user.
goals of the ai ->
    1. reduce cognitive load
    2. use sales technique like -
        1. confirmational bias exploitation
        2. mirroring
        3. foot in the door
    3. find the best offers/coupons for the users
    4. check inventory
    5. estimate delivery time
    6. actually make a transaction, basically use in app credits for this since RBI allows that.
    7. add observability, and post evaluation steps.
    8. maintain history for audit purposes.
    9. ensure it can use tool calls
    10. ensure it knows when to call which tool.
2. make tools for the ai to use
    - get_product_details
    - check_frame_compatibility
    - get_inventory
    - compare_products
    - get_delivery_estimate
    - add_to_cart
    - get_cart
    - create_checkout_session
    - authorize_purchase
3. ensure the webmcp, mcp, and the browser agent, all have the access to same underlying functions, giving a 
consistent and scalable experience across mediums.
4. ensure the ai use on the website is not entirely conversational neither it should be entirely leave the user unattended, it should be a sweet mix of both. the user should be able to explore on his own too along with getting ai help. and this should be true for even if the user is using his own browser use ai or using our built in ai or maybe using mcp.

issue:
damn, to enable webmcp, we need to opt in google trials for webmcp - https://developer.chrome.com/origintrials/#/trials/active and get a origin token. if i dont have that token i need to turn on expermintal feature flags.

since i am testing it on localhost for given time now, i dont need to use that, and can instead enable the feature flag.

the webmcp is working super fine and its looking very promising too.

the ai integration went well too, the site can now be properly controlled and used which is really a nice thing.

proud of: the ai has context of what the user is doing in the current session and can use that info to actually implement sales strategies, which is really nice.

todo:
1. DONE - now we need to imporve the ui a lot to make it feel not like an ai website but something which can be actually used by a user.
2. DONE - also we need to implement the try on feature, I am still very hesitant about how we should do it.
3. i also need to add coupons and all.
4. DONE - add inventory details and availablity.
5. DONE - add address and delivery time estimate and all.
6. DONE - make user history more rich to ensure we have as much information about the user as possible and we can enrich our ai with customer information.
7. DONE - add customer prescription information too and add a step to ensure the glasses gets ordered with the right prescription glasses.


issue:
DONE - the current mic option feels pretty boring with me trying to press it again and again.
i have a plan, lets make it sort of a live agent which can actually help. proper conversational type.

issue:
DONE - the current ui for the chat confirmation messages and stuff is too glitchy, need to fix it.

feature:
DONE - add a full ai mode option which can completely hide the complexity of the website and just show user a normal conversation which the user normally haves with an ai.

issue;
DONE - add guardrails in the ai to ensure user doesnt misuse our ai.

issue:
DONE - MCP clients can discover OAuth and start Google sign-in when they need the shopper’s account.

important stuff to add -
1. add coupons and all.
2. add recommendations like get together with this or something.
3. add better recommendation engine.


also:
deploy it on aws for sure, otherwise it wont be fun.